# Projeto 1 — Sistema de Finanças Pessoais

Portfólio: prova de modelagem de dados e construção do núcleo de uma aplicação
real. **O valor está nas REGRAS**, não na tela.

## O que este projeto prova

1. **Integridade no banco, não só em Python** — constraints reais em PostgreSQL
   (`CHECK valor > 0`, `CHECK quantidade > 0`, `CHECK saldo >= 0`, FKs, UNIQUEs,
   CHECK de tipo, transferência com contas distintas). Testes provam que o banco
   rejeita INSERTs diretos que violam as regras.
2. **Transferência transacional** — débito + crédito em uma única
   transação BEGIN/COMMIT, dois lançamentos com o **mesmo `transfer_id`**,
   valores iguais e positivos; saldo de origem insuficiente => **rollback
   completo** (nada persiste) e erro estruturado. Nenhum update solto de saldo.
3. **Relatório que fecha (invariante)** — `receitas - despesas` do mês deve
   igualar o delta de saldo das contas no período. Se divergir, o relatório
   diz `fechou: false` e lista as divergências com o diff. Presente no CLI
   (`--relatorio`) e na API (`GET /relatorio/mes`).
4. **Login** — hash bcrypt, JWT com expiração, rota protegida (sem token
   válido => 401), login não devolve segredo, hash nunca registrado em log.
5. **Filtros parametrizados com paginação** — período, conta, categoria, tipo;
   SQL montado apenas com placeholders `%s` — tentativas de injeção são
   rejeitadas como valor, nunca interpretadas.
6. **Metas** — por categoria/mês, com progresso; valor inválido rejeitado.

## Regras de negócio e códigos de erro

| Regra | Códigos de erro |
|---|---|
| Despesa/receita exige conta, categoria e data válidas; valor e quantidade > 0; NaN, string vazia, não numérica, negativo, bool => rejeição com motivo | `VALOR_INVALIDO`, `QUANTIDADE_INVALIDA`, `CONTA_INEXISTENTE`, `CONTA_INATIVA`, `CATEGORIA_INEXISTENTE`, `CATEGORIA_TIPO_INCOMPATIVEL`, `DATA_INVALIDA`, `PARAMETRO_INVALIDO` |
| Transferência em transação; origem precisa de saldo; mesma data e valores; rollback em falha; contas distintas | `SALDO_INSUFICIENTE`, `CONTAS_IGUAIS`, `CONTA_INEXISTENTE` |
| Fechamento mensal é invariante; divergência => relatório "não fecha" com diff por conta | relatório `fechou=false` + `divergencias` |
| Login com hash bcrypt; JWT expira; sem token => 401; segredo nunca na resposta nem no log | `CREDENCIAIS_INVALIDAS`, `TOKEN_INVALIDO`, `TOKEN_EXPIRADO`, `SENHA_INVALIDA` |
| SQL parametrizado sempre | `PARAMETRO_INVALIDO` |
| Meta: valor > 0, categoria de despesa, mês válido, única por categoria/mês | `META_INVALIDA`, `META_DUPLICADA` |

## Como rodar

Pré-requisitos: Python 3.12, PostgreSQL 17, libs de `requirements.txt`
(fastapi, uvicorn, PyJWT, bcrypt, psycopg2, pytest). **Nada de passlib nem
matplotlib.**

Credenciais: `config.py` lê variáveis de ambiente com default local; a senha
real fica em `config_local.py` (gitignored) ou via env. `.env.example` traz
placeholders — **nenhuma credencial é comitada**.

```powershell
cd C:\JASPEM\portfolio\projeto_01_financas
python -m financeira --aplicar-ddl      # DDL idempotente no schema financas
python -m financeira --semear           # dados de demonstração
python -m financeira --painel           # ciclo completo de demonstração
python -m financeira --relatorio 2026-12
python -m financeira --cenario-nao-fecha  # simula update solto e mostra detecção

# testes (schema financas_test, isolamento por teste com TRUNCATE)
python -m pytest testes -q --basetemp=C:\JASPEM\portfolio\projeto_01_financas\.pytest_tmp

# API
uvicorn api:app --port 8601
```

## Arquitetura

- `modelo.py` — DDL dos schemas com constraints reais no banco
- `banco.py` — conexão, helper de transação, migração idempotente, truncate
- `regras.py` — regras de negócio: validam ANTES de escrever; erro estruturado
  `{codigo, motivo}`; transações BEGIN/COMMIT
- `auth.py` — bcrypt, JWT, hash nunca em resposta/log
- `api.py` — FastAPI com todas as rotas documentadas
- `painel.py` — demonstração CLI do ciclo completo (sem GUI)
- `financeira.py` — CLI: `python -m financeira --semear` etc.
- `testes/` — pytest no schema `financas_test`, cobrindo todas as regras,
  casos inválidos, rollback e constraints do banco

Decisões: as constraints vivem no banco (Python valida antes para dar erro
amigável, mas o banco é a última linha de defesa); saldo é denormalizado em
`contas.saldo` e o invariante do relatório o confere contra os lançamentos;
schema dedicado `financas` num servidor compartilhado com pgvector — nada fora
dos dois schemas é tocado.

## Limitações declaradas

- `contas.saldo` é denormalizado: a correção depende do invariante de fechamento
  (reconciliação); não há trilha de auditoria de updates diretos.
- Cartão de crédito trata saldo como conta normal (sem faturação/ciclo).
- Sem UI: o entregável é o núcleo + CLI + API.
- Sem API de estorno de lançamento (delete com estorno de saldo).
- Metas só de despesa; não suportam categorias multi-conta.
- JWT não tem refresh nem revogação; segredo único por ambiente.
- Banco compartilhado: se outro schema sofrer carga, isolamento é por schema,
  não por servidor.

## Banco

Host/port/db/user em env; schemas dedicados `financas` (real) e
`financas_test` (testes). Tabelas: `usuarios`, `contas`, `categorias`,
`lancamentos`, `metas` + sequência `transfer_seq`.
