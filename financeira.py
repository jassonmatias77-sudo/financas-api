"""CLI do projeto: `python -m financeira --semear` (e outras opções).

Uso:
  python -m financeira --aplicar-ddl            # aplica DDL idempotente no schema
  python -m financeira --semear                 # dados de demonstração
  python -m financeira --relatorio 2026-12      # fechamento do mês (invariante)
  python -m financeira --painel                 # ciclo completo de demonstração
  python -m financeiro --cenario-nao-fecha      # demonstra divergência e restaura o banco
"""
import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

import banco
import config
import painel
import regras


def _hoje_mes():
    return dt.date.today().replace(day=1)


def aplicar_ddl(schema):
    n = banco.aplicar_ddl(schema)
    print(f"DDL aplicado no schema '{schema}': {n} statements, tabelas={banco.listar_tabelas(schema)}")


def semear(schema):
    conn = banco.conexao(schema)
    banco.aplicar_ddl(schema, conn)
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM contas")
    if cur.fetchone()[0] > 0:
        print("schema já tem contas; semeadura pularia para não duplicar. "
              "Use --painel para demonstração completa.")
        conn.close()
        return
    hoje = dt.date.today()
    conta_a = regras.criar_conta(conn, "Corrente", "corrente", 1500)
    conta_b = regras.criar_conta(conn, "Poupança", "poupanca", 800)
    cat_salario = regras.criar_categoria(conn, "Salário", "receita")
    cat_alim = regras.criar_categoria(conn, "Alimentação", "despesa")
    cat_lazer = regras.criar_categoria(conn, "Lazer", "despesa")
    regras.registrar_lancamento(conn, "receita", conta_a["id"], cat_salario["id"],
                                4200, hoje, descricao="Salário")
    regras.registrar_lancamento(conn, "despesa", conta_a["id"], cat_alim["id"],
                                260, hoje, quantidade=4, descricao="Compras de mercado")
    regras.registrar_lancamento(conn, "despesa", conta_a["id"], cat_lazer["id"],
                                90, hoje, descricao="Cinema")
    regras.transferir(conn, conta_a["id"], conta_b["id"], 300, hoje,
                      descricao="Reserva mensal")
    regras.criar_meta(conn, cat_alim["id"], _hoje_mes().isoformat(), 400)
    print(f"semeado no schema '{schema}': contas={conta_a['id']},{conta_b['id']} "
          f"4 lançamentos + 1 transferência (2 rows) + 1 meta")
    conn.close()


def relatorio(schema, mes):
    conn = banco.conexao(schema)
    r = regras.fechar_mes(conn, mes)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    conn.close()


def verificar(schema):
    """Prova de construção escrita em data/evidencia.json.

    Os números são contagens reais do banco, o resultado real do fechamento do
    mês e a contagem real de testes coletados. Quem escreve o post do portfólio
    lê este arquivo: nenhum número do post vem de fora dele.
    """
    conn = banco.conexao(schema)
    cur = conn.cursor()
    contagens = {}
    for t in ("contas", "categorias", "lancamentos", "metas", "usuarios"):
        cur.execute(f"SELECT COUNT(*) FROM {t}")
        contagens[t] = cur.fetchone()[0]
    r = regras.fechar_mes(conn, _hoje_mes().isoformat())
    tabelas = banco.listar_tabelas(schema)
    conn.close()

    p = subprocess.run([sys.executable, "-m", "pytest", "testes", "-q",
                        "--collect-only", "--basetemp=.pytest_tmp"],
                       capture_output=True, text=True,
                       cwd=str(Path(__file__).resolve().parent))
    m = re.search(r"collected (\d+) item", p.stdout)
    n_testes = int(m.group(1)) if m else 0

    evidencia = {
        "gerado_em": dt.datetime.now().isoformat(timespec="seconds"),
        "schema": schema,
        "tabelas": tabelas,
        "contas": contagens["contas"],
        "categorias": contagens["categorias"],
        "lancamentos": contagens["lancamentos"],
        "metas": contagens["metas"],
        "usuarios": contagens["usuarios"],
        "testes": n_testes,
        "relatorio_fecha": bool(r.get("fechou")),
        "relatorio": {
            "mes": r.get("mes"),
            "receitas": r.get("receitas"),
            "despesas": r.get("despesas"),
            "resultado_mes": r.get("resultado_mes"),
            "delta_saldo_contas": r.get("delta_saldo_contas"),
            "motivo": r.get("motivo"),
            "divergencias": r.get("divergencias"),
        },
    }
    destino = Path(__file__).resolve().parent / "data" / "evidencia.json"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(evidencia, ensure_ascii=False, indent=2),
                       encoding="utf-8")
    print(json.dumps(evidencia, ensure_ascii=False, indent=2))


def cenario_nao_fecha(schema):
    """Simula o 'update solto' proibido pela Regra 2 e mostra que o relatório
    detecta. Depois restaura o saldo para deixar o banco íntegro."""
    conn = banco.conexao(schema)
    banco.aplicar_ddl(schema, conn)
    cur = conn.cursor()
    cur.execute("SELECT id, nome, saldo FROM contas ORDER BY id LIMIT 1")
    row = cur.fetchone()
    if not row:
        print("sememe contas primeiro (--semear)")
        conn.close()
        return
    cid, nome, saldo_antes = row
    with conn:
        cur.execute("UPDATE contas SET saldo = saldo + 50 WHERE id = %s", (cid,))
        cur.execute("SELECT saldo FROM contas WHERE id = %s", (cid,))
        print(f"[cenario] update solto proibido aplicado: conta {nome} "
              f"saldo {saldo_antes} -> {float(cur.fetchone()[0])}")
    r = regras.fechar_mes(conn, _hoje_mes().isoformat())
    print(f"[cenario] fechou={r['fechou']} motivo={r['motivo']}")
    for d in r["divergencias"]:
        print(f"[cenario] divergência: conta {d['nome']} registrado={d['saldo_registrado']} "
              f"esperado={d['saldo_esperado']} diff={d['diff']}")
    with conn:
        cur.execute("UPDATE contas SET saldo = %s WHERE id = %s", (saldo_antes, cid))
        cur.execute("SELECT saldo FROM contas WHERE id = %s", (cid,))
        print(f"[cenario] saldo restaurado: {nome} -> {float(cur.fetchone()[0])} "
              f"(fechamento volta a fechar)")
    conn.close()


def main(argv=None):
    p = argparse.ArgumentParser(prog="financeira",
                                description="CLI do sistema de finanças pessoais")
    p.add_argument("--aplicar-ddl", action="store_true", help="aplica DDL idempotente")
    p.add_argument("--semear", action="store_true", help="semeia dados de demonstração")
    p.add_argument("--relatorio", metavar="YYYY-MM", help="relatório de fechamento do mês")
    p.add_argument("--painel", action="store_true", help="rodar o ciclo completo de demonstração")
    p.add_argument("--cenario-nao-fecha", action="store_true",
                   help="demonstra o relatório 'não fecha' e restaura o banco")
    p.add_argument("--verificar", action="store_true",
                   help="escreve data/evidencia.json com contagens reais e o fechamento")
    p.add_argument("--schema", default=config.SCHEMA,
                   help="schema alvo (validado; default: financas)")
    args = p.parse_args(argv)
    schema = banco.modelo.validar_schema(args.schema)
    if args.aplicar_ddl:
        aplicar_ddl(schema)
    if args.semear:
        semear(schema)
    if args.painel:
        painel.executar(schema)
    if args.relatorio:
        relatorio(schema, args.relatorio)
    if args.cenario_nao_fecha:
        cenario_nao_fecha(schema)
    if args.verificar:
        verificar(schema)
    if not any([args.aplicar_ddl, args.semear, args.painel, args.relatorio,
               args.cenario_nao_fecha, args.verificar]):
        p.print_help()


if __name__ == "__main__":
    main()
