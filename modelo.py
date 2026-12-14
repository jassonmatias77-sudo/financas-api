"""DDL dos schemas do sistema de finanças.

As regras de integridade vivem no BANCO, não só em Python:
- CHECK valor > 0 e quantidade > 0 em lancamentos e metas
- CHECK saldo >= 0 em contas
- CHECK de tipo (receita/despesa/transferencia_*)
- CHECK: transferência exige conta_destino e contas distintas
- CHECK: receita/despesa exigem categoria (categoria_id NOT NULL via CHECK)
- CHECK: meta.mes é o 1º dia do mês
- FK reais para contas/categorias; UNIQUE em contas.nome, categorias.nome,
  metas(categoria_id, mes), usuarios.email.

O schema é um identificador validado (regex) — nunca vem de entrada de usuário.
"""
import re

_SCHEMA_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def validar_schema(schema: str) -> str:
    if not _SCHEMA_RE.match(schema):
        raise ValueError(f"nome de schema inválido: {schema!r}")
    return schema


def ddl(schema: str):
    s = validar_schema(schema)
    return [
        f"CREATE SCHEMA IF NOT EXISTS {s}",
        f"""CREATE TABLE IF NOT EXISTS {s}.usuarios (
            id SERIAL PRIMARY KEY,
            email TEXT NOT NULL UNIQUE,
            nome TEXT NOT NULL,
            hash_password TEXT NOT NULL,
            criado_em TIMESTAMPTZ NOT NULL DEFAULT now()
        )""",
        f"""CREATE TABLE IF NOT EXISTS {s}.contas (
            id SERIAL PRIMARY KEY,
            nome TEXT NOT NULL UNIQUE,
            tipo TEXT NOT NULL CHECK (tipo IN ('corrente','poupanca','cartao','dinheiro','investimento')),
            saldo NUMERIC(14,2) NOT NULL DEFAULT 0 CHECK (saldo >= 0),
            saldo_inicial NUMERIC(14,2) NOT NULL DEFAULT 0 CHECK (saldo_inicial >= 0),
            ativa BOOLEAN NOT NULL DEFAULT TRUE,
            criada_em TIMESTAMPTZ NOT NULL DEFAULT now()
        )""",
        f"ALTER TABLE {s}.contas ADD COLUMN IF NOT EXISTS saldo_inicial NUMERIC(14,2) NOT NULL DEFAULT 0 CHECK (saldo_inicial >= 0)",
        f"""CREATE TABLE IF NOT EXISTS {s}.categorias (
            id SERIAL PRIMARY KEY,
            nome TEXT NOT NULL UNIQUE,
            tipo TEXT NOT NULL CHECK (tipo IN ('receita','despesa'))
        )""",
        f"CREATE SEQUENCE IF NOT EXISTS {s}.transfer_seq",
        f"""CREATE TABLE IF NOT EXISTS {s}.lancamentos (
            id SERIAL PRIMARY KEY,
            tipo TEXT NOT NULL CHECK (tipo IN ('receita','despesa','transferencia_saida','transferencia_entrada')),
            conta_id INTEGER NOT NULL REFERENCES {s}.contas(id),
            conta_destino_id INTEGER REFERENCES {s}.contas(id),
            categoria_id INTEGER REFERENCES {s}.categorias(id),
            valor NUMERIC(14,2) NOT NULL CHECK (valor > 0),
            quantidade NUMERIC(14,2) NOT NULL DEFAULT 1 CHECK (quantidade > 0),
            data DATE NOT NULL,
            transfer_id INTEGER,
            descricao TEXT,
            criado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT lanc_trans_contas CHECK (
                tipo NOT IN ('transferencia_saida','transferencia_entrada')
                OR (conta_destino_id IS NOT NULL AND conta_destino_id <> conta_id)
            ),
            CONSTRAINT lanc_categoria_obrigatoria CHECK (
                tipo NOT IN ('receita','despesa') OR categoria_id IS NOT NULL
            ),
            CONSTRAINT lanc_sem_destino_em_movimento CHECK (
                tipo NOT IN ('receita','despesa') OR conta_destino_id IS NULL
            )
        )""",
        f"""CREATE TABLE IF NOT EXISTS {s}.metas (
            id SERIAL PRIMARY KEY,
            categoria_id INTEGER NOT NULL REFERENCES {s}.categorias(id),
            mes DATE NOT NULL CHECK (EXTRACT(DAY FROM mes) = 1),
            valor NUMERIC(14,2) NOT NULL CHECK (valor > 0),
            criada_em TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (categoria_id, mes)
        )""",
        f"CREATE INDEX IF NOT EXISTS idx_lanc_data ON {s}.lancamentos (data)",
        f"CREATE INDEX IF NOT EXISTS idx_lanc_conta ON {s}.lancamentos (conta_id)",
        f"CREATE INDEX IF NOT EXISTS idx_lanc_categoria ON {s}.lancamentos (categoria_id)",
        f"CREATE INDEX IF NOT EXISTS idx_lanc_tipo ON {s}.lancamentos (tipo)",
        f"CREATE INDEX IF NOT EXISTS idx_lanc_transfer ON {s}.lancamentos (transfer_id)",
    ]
