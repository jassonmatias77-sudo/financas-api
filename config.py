"""Configuração: lê variáveis de ambiente com default local.

Credenciais reais NUNCA ficam em arquivos comitados: config_local.py e .env
estão no .gitignore. Use .env.example como placeholder. O banco compartilhado
com o pgvector do projeto JASPEM é usado SOMENTE pelos schemas `financas`
(mundo real) e `financas_test` (testes); nada fora deles é tocado.
"""
import os


def _carregar_local():
    try:
        import config_local  # gitignored: contém a senha real em dev local
        return config_local
    except ImportError:
        return None


_local = _carregar_local()

DB_HOST = os.environ.get("FINANCAS_DB_HOST", getattr(_local, "DB_HOST", "192.168.0.6"))
DB_PORT = int(os.environ.get("FINANCAS_DB_PORT", getattr(_local, "DB_PORT", "5433")))
DB_NAME = os.environ.get("FINANCAS_DB_NAME", getattr(_local, "DB_NAME", "jaspem_vector"))
DB_USER = os.environ.get("FINANCAS_DB_USER", getattr(_local, "DB_USER", "jaspem"))
DB_PASSWORD = os.environ.get("FINANCAS_DB_PASSWORD", getattr(_local, "DB_PASSWORD", ""))

SCHEMA = os.environ.get("FINANCAS_SCHEMA", "financas")
SCHEMA_TEST = os.environ.get("FINANCAS_SCHEMA_TEST", "financas_test")

JWT_SECRET = os.environ.get("FINANCAS_JWT_SECRET", getattr(_local, "JWT_SECRET", "dev-segredo-trocar-em-producao"))
JWT_EXPIRE_SECONDS = int(os.environ.get("FINANCAS_JWT_EXPIRE_SECONDS", "1800"))
