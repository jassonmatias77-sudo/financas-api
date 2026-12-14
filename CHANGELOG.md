# Changelog — Projeto 1: Sistema de Finanças Pessoais

Estilo Keep a Changelog.

## [1.0.0] - 2026-12-03

### Adicionado
- Schemas dedicados `financas` (real) e `financas_test` (testes) no PostgreSQL
  17.12 compartilhado com o pgvector do projeto JASPEM; DDL idempotente com
  constraints reais: `CHECK valor > 0`, `CHECK quantidade > 0`,
  `CHECK saldo >= 0`, FKs, UNIQUEs, CHECK de tipo, contas distintas em
  transferência, meta no 1º dia do mês.
- Regras de negócio (`regras.py`) com validação pré-escrita e erro
  estruturado `{codigo, motivo}`: registrar receita/despesa, transferência
  transacional com `transfer_id` comum, rollback por saldo insuficiente,
  fechamento mensal como invariante, metas com progresso, filtros com
  paginação em SQL parametrizado.
- Autenticação bcrypt + JWT com expiração (`auth.py`); login não devolve
  segredo; hash nunca registrado em log; rotas protegidas retornam 401 sem
  token válido.
- API FastAPI (`api.py`) com todas as rotas documentadas; CLI
  `python -m financeira --semear|--relatorio|--painel|--cenario-nao-fecha`;
  painel de demonstração (`painel.py`).
- Suite `testes/` no schema `financas_test` com isolamento por teste
  (TRUNCATE), cobrindo todas as regras, casos inválidos, rollback,
  constraints do banco e injeção de SQL como valor.
- `README.md`, `CHANGELOG.md`, `requirements.txt`, `.gitignore`,
  `.env.example` (placeholders, sem senha real), `rodar.ps1`.

### Decidido
- Constraints no banco, não só em Python; saldo denormalizado conferido pelo
  invariante de fechamento.
- Credenciais fora do controle de versão (`config_local.py`/`.env` gitignored).

### Limitado
- Sem estorno, sem UI, JWT sem refresh, metas só de despesa (ver README).
