"""Fixtures: todos os testes rodam NO SCHEMA `financas_test` com isolamento por
teste (TRUNCATE antes de cada teste). Nunca toca o schema `financas` nem tabelas
fora dos dois schemas dedicados."""
import os
import sys

# FORÇA o schema de testes antes de qualquer import de config
os.environ["FINANCAS_SCHEMA"] = os.environ.get("FINANCAS_SCHEMA_TEST", "financas_test")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import banco
import config
import regras


def pytest_configure():
    assert config.SCHEMA == "financas_test", \
        f"testes devem rodar em financas_test, schema={config.SCHEMA}"


@pytest.fixture(scope="session")
def ddl_session():
    conn = banco.conexao(config.SCHEMA)
    banco.aplicar_ddl(config.SCHEMA, conn)
    conn.close()


@pytest.fixture()
def conn(ddl_session):
    c = banco.conexao(config.SCHEMA)
    cur = c.cursor()
    for t in ("metas", "lancamentos", "contas", "categorias", "usuarios"):
        cur.execute(f"TRUNCATE {config.SCHEMA}.{t} RESTART IDENTITY CASCADE")
    c.commit()
    yield c
    c.close()


@pytest.fixture()
def client(conn):
    # depende de conn: TRUNCATE por teste -> isolamento também na API
    from fastapi.testclient import TestClient
    import api
    return TestClient(api.app)


@pytest.fixture()
def conta(conn):
    return {"corrente": regras.criar_conta(conn, "Corrente", "corrente", 500),
            "poupanca": regras.criar_conta(conn, "Poupança", "poupanca", 100)}


@pytest.fixture()
def cats(conn):
    return {"salario": regras.criar_categoria(conn, "Salário", "receita"),
            "alimentacao": regras.criar_categoria(conn, "Alimentação", "despesa")}


@pytest.fixture()
def token(client):
    resp = client.post("/auth/registro", json={
        "email": "tester@portfolio.local", "nome": "Tester", "senha": "SenhaForte123!"})
    assert resp.status_code == 201
    resp = client.post("/auth/login", json={
        "email": "tester@portfolio.local", "senha": "SenhaForte123!"})
    assert resp.status_code == 200
    return resp.json()["token"]
