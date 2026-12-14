"""Regra 3: o relatório mensal FECHA.
receitas - despesas do mês == delta de saldo das contas no período.
Se divergir, o relatório diz 'não fecha' com a lista de divergências."""
import datetime as dt

import pytest

import regras
from regras import ErroRegra

HOJE = dt.date.today()
MES = HOJE.replace(day=1)


def seed_mes(conn, conta, cats):
    regras.registrar_lancamento(conn, "receita", conta["corrente"]["id"],
                                cats["salario"]["id"], 1000, HOJE)
    regras.registrar_lancamento(conn, "despesa", conta["corrente"]["id"],
                                cats["alimentacao"]["id"], 400, HOJE)
    regras.transferir(conn, conta["corrente"]["id"], conta["poupanca"]["id"],
                      200, HOJE)


def test_relatorio_fecha_com_dados_coerentes(conn, conta, cats):
    seed_mes(conn, conta, cats)
    r = regras.fechar_mes(conn, MES.isoformat())
    assert r["receitas"] == 1000.0
    assert r["despesas"] == 400.0
    assert r["resultado_mes"] == 600.0  # 1000 - 400
    # transferências se cancelam entre contas; delta global = resultado do mês
    assert r["delta_saldo_contas"] == 600.0
    assert r["fechou"] is True
    assert r["divergencias"] == []


def test_relatorio_detecta_update_solto_e_nao_fecha(conn, conta, cats):
    seed_mes(conn, conta, cats)
    cur = conn.cursor()
    # 'update solto' proibido pela Regra 2: mexe no saldo sem lançamento
    with conn:
        cur.execute("UPDATE contas SET saldo = saldo + 50 WHERE id = %s",
                    (conta["corrente"]["id"],))
    r = regras.fechar_mes(conn, MES.isoformat())
    assert r["fechou"] is False
    assert len(r["divergencias"]) == 1
    d = r["divergencias"][0]
    assert d["nome"] == "Corrente"
    assert d["diff"] == 50.0
    assert "não fecha" in r["motivo"]


def test_relatorio_mes_sem_lancamentos(conn, conta, cats):
    r = regras.fechar_mes(conn, "2020-01")
    assert r["receitas"] == 0 and r["despesas"] == 0
    assert r["fechou"] is True


def test_relatorio_mesa_invalido_rejeitado(conn):
    with pytest.raises(ErroRegra) as ei:
        regras.fechar_mes(conn, "2020-13")
    assert ei.value.codigo == "DATA_INVALIDA"


def test_relatorio_na_api(client, token):
    # cria contas/categorias/lançamentos pela API
    a = client.post("/contas", json={"nome": "Corrente", "tipo": "corrente",
                                     "saldo_inicial": 500},
                    headers={"Authorization": f"Bearer {token}"})
    b = client.post("/contas", json={"nome": "Poupança", "tipo": "poupanca",
                                     "saldo_inicial": 100},
                    headers={"Authorization": f"Bearer {token}"})
    c1 = client.post("/categorias", json={"nome": "Salário", "tipo": "receita"},
                     headers={"Authorization": f"Bearer {token}"})
    c2 = client.post("/categorias", json={"nome": "Alimentação", "tipo": "despesa"},
                     headers={"Authorization": f"Bearer {token}"})
    mes = HOJE.isoformat()[:7]
    client.post("/lancamentos", json={"tipo": "receita", "conta_id": a.json()["id"],
                                      "categoria_id": c1.json()["id"], "valor": 1000,
                                      "data": HOJE.isoformat()},
                headers={"Authorization": f"Bearer {token}"})
    client.post("/lancamentos", json={"tipo": "despesa", "conta_id": a.json()["id"],
                                      "categoria_id": c2.json()["id"], "valor": 400,
                                      "data": HOJE.isoformat()},
                headers={"Authorization": f"Bearer {token}"})
    r = client.get(f"/relatorio/mes?mes={mes}",
                   headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    j = r.json()
    assert j["fechou"] is True
    assert j["resultado_mes"] == 600.0
