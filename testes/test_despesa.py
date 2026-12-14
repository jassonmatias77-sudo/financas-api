"""Regra 1: despesa não pode ter valor inválido; exige conta, categoria e data
válidas. Rejeição explícita com código e motivo."""
import datetime as dt
import math

import pytest
import psycopg2

import regras
from regras import ErroRegra

HOJE = dt.date.today()

VALORES_INVALIDOS = [0, -10, -0.01, "abc", "", None, float("nan"), float("inf"), True]
QUANTIDADES_INVALIDAS = [0, -1, "x", "", None, float("nan"), True]


@pytest.mark.parametrize("valor", VALORES_INVALIDOS)
def test_despesa_valor_invalido_rejeitado(conn, conta, cats, valor):
    with pytest.raises(ErroRegra) as ei:
        regras.registrar_lancamento(conn, "despesa", conta["corrente"]["id"],
                                    cats["alimentacao"]["id"], valor, HOJE)
    e = ei.value
    assert e.codigo == "VALOR_INVALIDO"
    assert e.motivo  # motivo explícito presente


@pytest.mark.parametrize("q", QUANTIDADES_INVALIDAS)
def test_despesa_quantidade_invalida_rejeitada(conn, conta, cats, q):
    with pytest.raises(ErroRegra) as ei:
        regras.registrar_lancamento(conn, "despesa", conta["corrente"]["id"],
                                    cats["alimentacao"]["id"], 50, HOJE, quantidade=q)
    assert ei.value.codigo == "QUANTIDADE_INVALIDA"


def test_despesa_valida_persiste_e_update_saldo(conn, conta, cats):
    r = regras.registrar_lancamento(conn, "despesa", conta["corrente"]["id"],
                                    cats["alimentacao"]["id"], 120, HOJE, quantidade=2)
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM lancamentos WHERE id = %s", (r["id"],))
    assert cur.fetchone()[0] == 1
    cur.execute("SELECT saldo FROM contas WHERE id = %s", (conta["corrente"]["id"],))
    assert float(cur.fetchone()[0]) == 500 - 120


def test_despesa_conta_inexistente(conn, cats):
    with pytest.raises(ErroRegra) as ei:
        regras.registrar_lancamento(conn, "despesa", 9999,
                                    cats["alimentacao"]["id"], 10, HOJE)
    assert ei.value.codigo == "CONTA_INEXISTENTE"
    assert ei.value.status == 404


def test_despesa_sem_categoria_rejeitada(conn, conta):
    with pytest.raises(ErroRegra) as ei:
        regras.registrar_lancamento(conn, "despesa", conta["corrente"]["id"],
                                    None, 10, HOJE)
    assert ei.value.codigo == "CATEGORIA_INEXISTENTE"


def test_despesa_categoria_inexistente(conn, conta):
    with pytest.raises(ErroRegra) as ei:
        regras.registrar_lancamento(conn, "despesa", conta["corrente"]["id"],
                                    9999, 10, HOJE)
    assert ei.value.codigo == "CATEGORIA_INEXISTENTE"


def test_despesa_categoria_tipo_errado(conn, conta, cats):
    # categoria de receita não aceita despesa
    with pytest.raises(ErroRegra) as ei:
        regras.registrar_lancamento(conn, "despesa", conta["corrente"]["id"],
                                    cats["salario"]["id"], 10, HOJE)
    assert ei.value.codigo == "CATEGORIA_TIPO_INCOMPATIVEL"


@pytest.mark.parametrize("data", ["2026-13-40", "", "abc", "2099-01-01", None])
def test_despesa_data_invalida_rejeitada(conn, conta, cats, data):
    with pytest.raises(ErroRegra) as ei:
        regras.registrar_lancamento(conn, "despesa", conta["corrente"]["id"],
                                    cats["alimentacao"]["id"], 10, data)
    assert ei.value.codigo == "DATA_INVALIDA"


def test_despesa_saldo_insuficiente_rejeitada(conn, conta, cats):
    with pytest.raises(ErroRegra) as ei:
        regras.registrar_lancamento(conn, "despesa", conta["poupanca"]["id"],
                                    cats["alimentacao"]["id"], 500, HOJE)
    assert ei.value.codigo == "SALDO_INSUFICIENTE"
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM lancamentos")
    assert cur.fetchone()[0] == 0  # nada foi escrito


def test_despesa_conta_id_nao_inteiro_rejeitado(conn, cats):
    # parâmetro que tenta injeção é rejeitado como valor, nunca interpretado
    with pytest.raises(ErroRegra) as ei:
        regras.registrar_lancamento(conn, "despesa", "1; DROP TABLE lancamentos--",
                                    cats["alimentacao"]["id"], 10, HOJE)
    assert ei.value.codigo == "PARAMETRO_INVALIDO"
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM lancamentos")  # tabela segue existindo


def test_constraint_banco_valor_positivo(conn, conta, cats):
    # prova que o CHECK existe no BANCO, não só em Python
    cur = conn.cursor()
    with pytest.raises(psycopg2.errors.CheckViolation):
        cur.execute(
            "INSERT INTO lancamentos (tipo, conta_id, categoria_id, valor, data) "
            "VALUES ('despesa', %s, %s, -5, %s)",
            (conta["corrente"]["id"], cats["alimentacao"]["id"], HOJE),
        )
        conn.rollback()


def test_constraint_banco_despesa_exige_categoria(conn, conta):
    cur = conn.cursor()
    with pytest.raises(psycopg2.errors.CheckViolation):
        cur.execute(
            "INSERT INTO lancamentos (tipo, conta_id, valor, data) "
            "VALUES ('despesa', %s, 5, %s)",
            (conta["corrente"]["id"], HOJE),
        )
        conn.rollback()
