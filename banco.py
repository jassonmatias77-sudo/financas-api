"""Conexão, transação e migração idempotente.

- conexao(schema): abre conexão com search_path no schema validado.
- transacao(conn): contexto BEGIN/COMMIT com ROLLBACK em exceção.
- aplicar_ddl(schema): aplica o DDL de modelo.py (idempotente: IF NOT EXISTS).
- truncar(schema): limpa todas as tabelas do schema (isolamento por teste).
"""
import contextlib

import psycopg2

import config
import modelo


def conexao(schema: str = None):
    schema = schema or config.SCHEMA
    modelo.validar_schema(schema)
    conn = psycopg2.connect(
        host=config.DB_HOST,
        port=config.DB_PORT,
        dbname=config.DB_NAME,
        user=config.DB_USER,
        password=config.DB_PASSWORD,
    )
    conn.autocommit = False
    cur = conn.cursor()
    cur.execute("SET search_path TO %s, public", (schema,))
    conn.commit()
    return conn


@contextlib.contextmanager
def transacao(conn):
    """BEGIN/COMMIT; ROLLBACK se qualquer exceção ocorrer dentro do bloco."""
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def aplicar_ddl(schema: str, conn=None) -> int:
    """Aplica o DDL idempotente no schema. Retorna nº de statements executados."""
    schema = modelo.validar_schema(schema)
    propria = conn is None
    if propria:
        conn = conexao(schema)
    n = 0
    for stmt in modelo.ddl(schema):
        cur = conn.cursor()
        cur.execute(stmt)
        n += 1
    conn.commit()
    if propria:
        conn.close()
    return n


def tabelas(schema: str = None):
    schema = modelo.validar_schema(schema or config.SCHEMA)
    # ordem: filhos antes de pais (FK)
    return ["metas", "lancamentos", "contas", "categorias", "usuarios"]


def truncar(schema: str = None, conn=None) -> None:
    schema = modelo.validar_schema(schema or config.SCHEMA)
    propria = conn is None
    if propria:
        conn = conexao(schema)
    cur = conn.cursor()
    for t in tabelas(schema):
        cur.execute(f"TRUNCATE {schema}.{t} RESTART IDENTITY CASCADE")
    conn.commit()
    if propria:
        conn.close()


def listar_tabelas(schema: str = None) -> list:
    """Tabelas reais existentes no schema no servidor."""
    schema = modelo.validar_schema(schema or config.SCHEMA)
    conn = conexao(schema)
    cur = conn.cursor()
    cur.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = %s ORDER BY table_name",
        (schema,),
    )
    nomes = [r[0] for r in cur.fetchall()]
    conn.close()
    return nomes
