"""Regra 5: filtros por período, conta, categoria e tipo com paginação.
SQL 100% parametrizado; nada de string formatada com valores."""
import datetime as dt

import pytest

import regras
from regras import ErroRegra

HOJE = dt.date.today()


def seed(conn, conta, cats):
    regras.registrar_lancamento(conn, "receita", conta["corrente"]["id"],
                                cats["salario"]["id"], 1000, HOJE)
    regras.registrar_lancamento(conn, "despesa", conta["corrente"]["id"],
                                cats["alimentacao"]["id"], 100, HOJE)
    regras.registrar_lancamento(conn, "despesa", conta["corrente"]["id"],
                                cats["alimentacao"]["id"], 200, HOJE)
    regras.transferir(conn, conta["corrente"]["id"], conta["poupanca"]["id"],
                      50, HOJE)


def test_filtro_por_periodo(conn, conta, cats):
    seed(conn, conta, cats)
    r = regras.listar_lancamentos(conn, data_ini=HOJE, data_fim=HOJE)
    assert r["total"] == 5  # 3 movimentos + 2 lançamentos da transferência
    futuro = HOJE + dt.timedelta(days=30)
    r = regras.listar_lancamentos(conn, data_ini=futuro, data_fim=futuro)
    assert r["total"] == 0


def test_filtro_por_conta_e_categoria_e_tipo(conn, conta, cats):
    seed(conn, conta, cats)
    # na poupança: apenas a entrada da transferência (despesas ficam na corrente)
    r = regras.listar_lancamentos(conn, conta_id=conta["poupanca"]["id"])
    assert r["total"] == 1
    r = regras.listar_lancamentos(conn, categoria_id=cats["alimentacao"]["id"])
    assert r["total"] == 2
    r = regras.listar_lancamentos(conn, tipo="despesa")
    assert r["total"] == 2
    r = regras.listar_lancamentos(conn, tipo="transferencia_saida")
    assert r["total"] == 1
    # combinação de filtros
    r = regras.listar_lancamentos(conn, conta_id=conta["corrente"]["id"],
                                  tipo="receita")
    assert r["total"] == 1


def test_paginacao(conn, conta, cats):
    seed(conn, conta, cats)
    p1 = regras.listar_lancamentos(conn, pagina=1, tamanho=2)
    p2 = regras.listar_lancamentos(conn, pagina=2, tamanho=2)
    assert p1["total"] == 5 and p1["paginas"] == 3
    assert len(p1["itens"]) == 2 and len(p2["itens"]) == 2
    ids1 = {i["id"] for i in p1["itens"]}
    ids2 = {i["id"] for i in p2["itens"]}
    assert ids1.isdisjoint(ids2)  # páginas não se sobrepõem


def test_parametros_injetados_sao_tratados_como_valores(conn, conta, cats):
    seed(conn, conta, cats)
    # tentativa clássica de injeção: vira PARAMETRO_INVALIDO, nunca SQL
    with pytest.raises(ErroRegra) as ei:
        regras.listar_lancamentos(conn, conta_id="1; DROP TABLE lancamentos--")
    assert ei.value.codigo == "PARAMETRO_INVALIDO"
    r = regras.listar_lancamentos(conn)
    assert r["total"] == 5  # tabela intacta
    with pytest.raises(ErroRegra):
        regras.listar_lancamentos(conn, tipo="despesa'); DROP TABLE contas;--")


def test_data_invalida_em_filtro_rejeitada(conn, conta, cats):
    with pytest.raises(ErroRegra) as ei:
        regras.listar_lancamentos(conn, data_ini="not-a-date")
    assert ei.value.codigo == "DATA_INVALIDA"


def test_filtros_na_api(client, token):
    a = client.post("/contas", json={"nome": "Corrente", "tipo": "corrente",
                                     "saldo_inicial": 500},
                    headers={"Authorization": f"Bearer {token}"})
    cat = client.post("/categorias", json={"nome": "Alimentação", "tipo": "despesa"},
                      headers={"Authorization": f"Bearer {token}"})
    for v in (10, 20, 30):
        client.post("/lancamentos", json={"tipo": "despesa",
                                          "conta_id": a.json()["id"],
                                          "categoria_id": cat.json()["id"],
                                          "valor": v, "data": HOJE.isoformat()},
                    headers={"Authorization": f"Bearer {token}"})
    r = client.get(f"/lancamentos?conta_id={a.json()['id']}&tipo=despesa"
                   f"&pagina=1&tamanho=2",
                   headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    j = r.json()
    assert j["total"] == 3 and len(j["itens"]) == 2
    r = client.get("/lancamentos?conta_id=zz",
                   headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 400
    assert r.json()["erro"]["codigo"] == "PARAMETRO_INVALIDO"
