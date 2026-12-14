"""Regra 2: transferência afeta 2 contas em UMA transação.
Débito+crédito, valores iguais e positivos, mesmo transfer_id nos dois
lançamentos; saldo insuficiente => rollback e erro; nunca update solto."""
import datetime as dt

import pytest

import regras
from regras import ErroRegra

HOJE = dt.date.today()


def test_transferencia_valida_dois_lancamentos_mesmo_id(conn, conta):
    t = regras.transferir(conn, conta["corrente"]["id"], conta["poupanca"]["id"],
                          200, HOJE, descricao="aplicação")
    cur = conn.cursor()
    cur.execute(
        "SELECT id, tipo, conta_id, conta_destino_id, valor, transfer_id "
        "FROM lancamentos WHERE transfer_id = %s ORDER BY id",
        (t["transfer_id"],),
    )
    rows = cur.fetchall()
    assert len(rows) == 2
    (i1, ti1, c1, d1, v1, tid1), (i2, ti2, c2, d2, v2, tid2) = rows
    assert {ti1, ti2} == {"transferencia_saida", "transferencia_entrada"}
    assert tid1 == tid2 == t["transfer_id"]
    assert float(v1) == float(v2) == 200.0  # valores iguais e positivos
    cur.execute("SELECT saldo FROM contas WHERE id = %s", (conta["corrente"]["id"],))
    assert float(cur.fetchone()[0]) == 500 - 200
    cur.execute("SELECT saldo FROM contas WHERE id = %s", (conta["poupanca"]["id"],))
    assert float(cur.fetchone()[0]) == 100 + 200


def test_transferencia_saldo_insuficiente_rollback_total(conn, conta):
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM lancamentos")
    n0 = cur.fetchone()[0]
    with pytest.raises(ErroRegra) as ei:
        regras.transferir(conn, conta["corrente"]["id"], conta["poupanca"]["id"],
                          99999, HOJE)
    e = ei.value
    assert e.codigo == "SALDO_INSUFICIENTE"
    assert e.status == 409
    # ROLLBACK: nada persistiu — nem lançamentos, nem saldos alterados
    cur.execute("SELECT COUNT(*) FROM lancamentos")
    assert cur.fetchone()[0] == n0
    cur.execute("SELECT saldo FROM contas WHERE id = %s", (conta["corrente"]["id"],))
    assert float(cur.fetchone()[0]) == 500
    cur.execute("SELECT saldo FROM contas WHERE id = %s", (conta["poupanca"]["id"],))
    assert float(cur.fetchone()[0]) == 100


def test_transferencia_contas_iguais_rejeitada(conn, conta):
    with pytest.raises(ErroRegra) as ei:
        regras.transferir(conn, conta["corrente"]["id"], conta["corrente"]["id"],
                          10, HOJE)
    assert ei.value.codigo == "CONTAS_IGUAIS"


def test_transferencia_valores_invalidos_rejeitados(conn, conta):
    for v in [0, -5, "", "abc", None, float("nan")]:
        with pytest.raises(ErroRegra) as ei:
            regras.transferir(conn, conta["corrente"]["id"], conta["poupanca"]["id"],
                              v, HOJE)
        assert ei.value.codigo == "VALOR_INVALIDO"


def test_transferencia_conta_destino_inexistente_rollback(conn, conta):
    with pytest.raises(ErroRegra) as ei:
        regras.transferir(conn, conta["corrente"]["id"], 9999, 100, HOJE)
    assert ei.value.codigo == "CONTA_INEXISTENTE"
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM lancamentos")
    assert cur.fetchone()[0] == 0
    cur.execute("SELECT saldo FROM contas WHERE id = %s", (conta["corrente"]["id"],))
    assert float(cur.fetchone()[0]) == 500  # débito não ficou sozinho


def test_constraint_banco_transferencia_exige_contas_distintas(conn, conta):
    cur = conn.cursor()
    with pytest.raises(psycopg2_errors_check()):
        cur.execute(
            "INSERT INTO lancamentos (tipo, conta_id, conta_destino_id, valor, data) "
            "VALUES ('transferencia_saida', %s, %s, 10, %s)",
            (conta["corrente"]["id"], conta["corrente"]["id"], HOJE),
        )
        conn.rollback()


def psycopg2_errors_check():
    import psycopg2.errors
    return psycopg2.errors.CheckViolation
