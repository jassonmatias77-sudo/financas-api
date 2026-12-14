"""Painel de demonstração (CLI, sem GUI): roda o ciclo completo.

Cria contas e categorias, registra receitas/despesas, faz uma transferência,
tenta uma transferência com saldo insuficiente (rollback), tenta despesa
inválida (rejeição estruturada) e gera o relatório do mês com o fechamento.
"""
import datetime as dt

import banco
import config
import regras


def executar(schema=None, conn=None):
    schema = schema or config.SCHEMA
    propria = conn is None
    if propria:
        conn = banco.conexao(schema)
        banco.aplicar_ddl(schema, conn)

    hoje = dt.date.today()
    mes = hoje.replace(day=1)

    print("== Painel de finanças pessoais ==")

    # 1. contas e categorias (get-or-create: painel é re-executável)
    conta_a = regras.obter_ou_criar_conta(conn, "Corrente Demo", "corrente", 1000)
    conta_b = regras.obter_ou_criar_conta(conn, "Poupança Demo", "poupanca", 500)
    cat_salario = regras.obter_ou_criar_categoria(conn, "Salário", "receita")
    cat_alim = regras.obter_ou_criar_categoria(conn, "Alimentação", "despesa")
    cat_moradia = regras.obter_ou_criar_categoria(conn, "Moradia", "despesa")
    print(f"contas: {conta_a['nome']} saldo {conta_a['saldo']}, "
          f"{conta_b['nome']} saldo {conta_b['saldo']}")
    print(f"categorias: {cat_salario['nome']}, {cat_alim['nome']}, {cat_moradia['nome']}")

    # 2. lançamentos (idempotentes: marca painel-demo evita duplicar em re-execução)
    cur = conn.cursor()

    def _ja_feito(desc):
        cur.execute("SELECT id FROM lancamentos WHERE descricao = %s", (desc,))
        return cur.fetchone()

    for desc, tipo, valor, qtd, cat in (
        ("painel-demo: salario", "receita", 3000, 1, cat_salario),
        ("painel-demo: mercados", "despesa", 150, 10, cat_alim),
        ("painel-demo: aluguel", "despesa", 900, 1, cat_moradia),
    ):
        if _ja_feito(desc):
            print(f"lançamento '{desc}' já registrado (re-execução; não duplica)")
            continue
        r = regras.registrar_lancamento(conn, tipo, conta_a["id"], cat["id"],
                                        valor, hoje, quantidade=qtd,
                                        descricao=desc)
        print(f"{tipo} id={r['id']} valor={valor} quantidade={qtd} -> saldo {r['novo_saldo']}")

    # 3. transferência (transação com débito + crédito, mesmo transfer_id)
    desc = "painel-demo: aplicacao"
    if not _ja_feito(desc):
        t = regras.transferir(conn, conta_a["id"], conta_b["id"], 200, hoje,
                              descricao=desc)
        print(f"transferência transfer_id={t['transfer_id']}: "
              f"saida id={t['lancamento_saida_id']} / entrada id={t['lancamento_entrada_id']} "
              f"valor=200 de {t['origem']} para {t['destino']}")
    else:
        print(f"transferência '{desc}' já registrada (re-execução; não duplica)")

    # 4. casos inválidos: rejeição explícita
    try:
        regras.registrar_lancamento(conn, "despesa", conta_a["id"], cat_alim["id"],
                                    -10, hoje, quantidade=1)
    except regras.ErroRegra as e:
        print(f"despesa inválida rejeitada: {e.corpo()}")
    try:
        regras.transferir(conn, conta_a["id"], conta_b["id"], 999999, hoje)
    except regras.ErroRegra as e:
        print(f"transferência com saldo insuficiente: {e.corpo()} (rollback, nada persistido)")

    # 5. meta com progresso (get-or-create)
    try:
        meta = regras.criar_meta(conn, cat_alim["id"], mes.isoformat(), 200)
    except regras.ErroRegra as e:
        if e.codigo == "META_DUPLICADA":
            metas = regras.listar_metas(conn, mes.isoformat())
            meta = next(m for m in metas if m["categoria_id"] == cat_alim["id"])
        else:
            raise
    prog = regras.progresso_meta(conn, meta["id"])
    print(f"meta {prog['categoria']} {prog['mes']} valor={prog['valor']} "
          f"gasto={prog['gasto']} progresso={prog['progresso_pct']}%")

    # 6. relatório mensal com invariante de fechamento
    rel = regras.fechar_mes(conn, mes.isoformat())
    print(f"relatório {rel['mes']}: receitas={rel['receitas']} despesas={rel['despesas']} "
          f"resultado={rel['resultado_mes']} delta_contas={rel['delta_saldo_contas']} "
          f"fechou={rel['fechou']}")
    for c in rel["contas"]:
        print(f"  conta {c['nome']}: registrado={c['saldo_registrado']} "
              f"esperado={c['saldo_esperado']}")
    for d in rel["divergencias"]:
        print(f"  DIVERGÊNCIA conta {d['nome']}: registrado={d['saldo_registrado']} "
              f"esperado={d['saldo_esperado']} diff={d['diff']}")
    if propria:
        conn.close()
    return rel


if __name__ == "__main__":
    executar()
