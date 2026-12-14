"""Regra 6: metas por categoria/mês com progresso e validação de valor."""
import datetime as dt

import pytest
import psycopg2

import regras
from regras import ErroRegra

HOJE = dt.date.today()
MES = HOJE.isoformat()[:7]


def test_meta_valida_e_progresso(conn, conta, cats):
    m = regras.criar_meta(conn, cats["alimentacao"]["id"], MES, 200)
    assert m["valor"] == 200.0
    regras.registrar_lancamento(conn, "despesa", conta["corrente"]["id"],
                                cats["alimentacao"]["id"], 150, HOJE)
    prog = regras.progresso_meta(conn, m["id"])
    assert prog["gasto"] == 150.0
    assert prog["progresso_pct"] == 75.0
    assert prog["ultrapassada"] is False
    regras.registrar_lancamento(conn, "despesa", conta["corrente"]["id"],
                                cats["alimentacao"]["id"], 100, HOJE)
    prog = regras.progresso_meta(conn, m["id"])
    assert prog["gasto"] == 250.0
    assert prog["ultrapassada"] is True


@pytest.mark.parametrize("valor", [0, -10, "", "abc", None, float("nan"), float("inf")])
def test_meta_valor_invalido_rejeitado(conn, cats, valor):
    with pytest.raises(ErroRegra) as ei:
        regras.criar_meta(conn, cats["alimentacao"]["id"], MES, valor)
    assert ei.value.codigo == "META_INVALIDA"


def test_meta_duplicada_rejeitada(conn, cats):
    regras.criar_meta(conn, cats["alimentacao"]["id"], MES, 200)
    with pytest.raises(ErroRegra) as ei:
        regras.criar_meta(conn, cats["alimentacao"]["id"], MES, 300)
    assert ei.value.codigo == "META_DUPLICADA"
    assert ei.value.status == 409


def test_meta_em_categoria_de_receita_rejeitada(conn, cats):
    with pytest.raises(ErroRegra) as ei:
        regras.criar_meta(conn, cats["salario"]["id"], MES, 100)
    assert ei.value.codigo == "CATEGORIA_TIPO_INCOMPATIVEL"


def test_meta_mes_invalido_rejeitado(conn, cats):
    with pytest.raises(ErroRegra) as ei:
        regras.criar_meta(conn, cats["alimentacao"]["id"], "2026-13", 100)
    assert ei.value.codigo == "DATA_INVALIDA"


def test_constraint_banco_meta_valor_positivo(conn, cats):
    # CHECK do banco: não depende de validação em Python
    cur = conn.cursor()
    with pytest.raises(psycopg2.errors.CheckViolation):
        cur.execute("INSERT INTO metas (categoria_id, mes, valor) VALUES (%s, %s, %s)",
                    (cats["alimentacao"]["id"], HOJE.replace(day=1), -5))
        conn.rollback()


def test_metas_na_api(client, token):
    cat = client.post("/categorias", json={"nome": "Lazer", "tipo": "despesa"},
                      headers={"Authorization": f"Bearer {token}"})
    r = client.post("/metas", json={"categoria_id": cat.json()["id"],
                                    "mes": MES, "valor": 100},
                    headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 201
    r = client.post("/metas", json={"categoria_id": cat.json()["id"],
                                    "mes": MES, "valor": -1},
                    headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 400
    assert r.json()["erro"]["codigo"] == "META_INVALIDA"
