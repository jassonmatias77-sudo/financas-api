"""Regras de negócio do sistema de finanças (o coração do projeto).

Princípios:
- Validar ANTES de escrever; erro estruturado {codigo, motivo} com status HTTP.
- Toda escrita em TRANSAÇÃO (BEGIN/COMMIT com ROLLBACK em falha).
- Transferência = 1 transação com débito+crédito, valores iguais e positivos,
  mesmo transfer_id nos dois lançamentos; saldo insuficiente => rollback e erro.
- Relatório mensal é um INVARIANTE: receitas - despesas do mês deve igualar o
  delta de saldo das contas no período; divergência => relatório "não fecha".
- Nenhum "update solto" de saldo: saldo muda apenas junto com lançamento.
- SQL sempre parametrizado (%s); valores nunca entram formatados na string.
"""
import datetime as dt
import math

import psycopg2
import psycopg2.extras

from banco import transacao


class ErroRegra(Exception):
    def __init__(self, codigo: str, motivo: str, status: int = 400):
        super().__init__(f"{codigo}: {motivo}")
        self.codigo = codigo
        self.motivo = motivo
        self.status = status

    def corpo(self) -> dict:
        return {"erro": {"codigo": self.codigo, "motivo": self.motivo}}


# ------------------------------------------------------------------ validadores

def validar_numero(bruto, campo: str, codigo: str = "VALOR_INVALIDO") -> float:
    """Aceita int/float estritos. Rejeita None, bool, string vazia, não numérica,
    NaN e infinito, com motivo explícito."""
    if bruto is None:
        raise ErroRegra(codigo, f"{campo} ausente")
    if isinstance(bruto, bool):
        raise ErroRegra(codigo, f"{campo} não pode ser booleano")
    if isinstance(bruto, str):
        bruto = bruto.strip()
        if bruto == "":
            raise ErroRegra(codigo, f"{campo} é string vazia")
        try:
            bruto = float(bruto)
        except ValueError:
            raise ErroRegra(codigo, f"{campo} não é numérico: {bruto!r}")
    elif not isinstance(bruto, (int, float)):
        raise ErroRegra(codigo, f"{campo} tem tipo inválido: {type(bruto).__name__}")
    f = float(bruto)
    if math.isnan(f):
        raise ErroRegra(codigo, f"{campo} é NaN")
    if math.isinf(f):
        raise ErroRegra(codigo, f"{campo} é infinito")
    return f


def validar_positivo(bruto, campo: str, codigo: str = "VALOR_INVALIDO") -> float:
    f = validar_numero(bruto, campo, codigo)
    if f <= 0:
        raise ErroRegra(codigo, f"{campo} deve ser > 0; recebido {f}")
    return f


def validar_int(bruto, campo: str) -> int:
    """Id/parâmetro inteiro. Strings numéricas são aceitas; qualquer outra coisa
    é rejeitada — o que neutraliza injeção de SQL via parâmetro."""
    if isinstance(bruto, bool):
        raise ErroRegra("PARAMETRO_INVALIDO", f"{campo} não pode ser booleano")
    if isinstance(bruto, str):
        s = bruto.strip()
        try:
            bruto = int(s)
        except ValueError:
            raise ErroRegra("PARAMETRO_INVALIDO", f"{campo} não é inteiro: {s!r}")
    elif isinstance(bruto, float):
        raise ErroRegra("PARAMETRO_INVALIDO", f"{campo} não é inteiro: {bruto}")
    if not isinstance(bruto, int):
        raise ErroRegra("PARAMETRO_INVALIDO", f"{campo} tem tipo inválido")
    if bruto <= 0:
        raise ErroRegra("PARAMETRO_INVALIDO", f"{campo} deve ser > 0; recebido {bruto}")
    return bruto


def validar_data(bruto) -> dt.date:
    """Data ISO (YYYY-MM-DD) válida, no passado/presente, em intervalo razoável."""
    if isinstance(bruto, dt.datetime):
        d = bruto.date()
    elif isinstance(bruto, dt.date):
        d = bruto
    elif isinstance(bruto, str):
        s = bruto.strip()
        if s == "":
            raise ErroRegra("DATA_INVALIDA", "data é string vazia")
        try:
            d = dt.date.fromisoformat(s)
        except ValueError:
            raise ErroRegra("DATA_INVALIDA", f"data não é YYYY-MM-DD válida: {s!r}")
    else:
        raise ErroRegra("DATA_INVALIDA", f"data tem tipo inválido: {type(bruto).__name__}")
    if d < dt.date(1970, 1, 1) or d > dt.date(2100, 12, 31):
        raise ErroRegra("DATA_INVALIDA", f"data fora do intervalo 1970..2100: {d}")
    if d > dt.date.today():
        raise ErroRegra("DATA_INVALIDA", f"data no futuro: {d}")
    return d


def validar_data_filtro(bruto) -> dt.date:
    """Data de filtro: aceita YYYY-MM-DD válido no intervalo 1970..2100.
    Diferente de lançamento, um filtro pode mirar o futuro."""
    if isinstance(bruto, dt.datetime):
        return bruto.date()
    if isinstance(bruto, dt.date):
        return bruto
    if isinstance(bruto, str):
        s = bruto.strip()
        try:
            d = dt.date.fromisoformat(s)
        except ValueError:
            raise ErroRegra("DATA_INVALIDA", f"data de filtro não é YYYY-MM-DD válida: {s!r}")
        if d < dt.date(1970, 1, 1) or d > dt.date(2100, 12, 31):
            raise ErroRegra("DATA_INVALIDA", f"data de filtro fora do intervalo 1970..2100: {d}")
        return d
    raise ErroRegra("DATA_INVALIDA", f"data de filtro tem tipo inválido: {type(bruto).__name__}")


def validar_mes(bruto) -> dt.date:
    """YYYY-MM (ou YYYY-MM-DD) convertido para o 1º dia do mês."""
    if isinstance(bruto, dt.datetime):
        bruto = bruto.date()
    if isinstance(bruto, dt.date):
        d = bruto
    elif isinstance(bruto, str):
        s = bruto.strip()
        if len(s) == 7:
            s += "-01"
        try:
            d = dt.date.fromisoformat(s)
        except ValueError:
            raise ErroRegra("DATA_INVALIDA", f"mês inválido: {bruto!r} (use YYYY-MM)")
    else:
        raise ErroRegra("DATA_INVALIDA", f"mês tem tipo inválido: {type(bruto).__name__}")
    return d.replace(day=1)


def _mes_seguinte(mes: dt.date) -> dt.date:
    if mes.month == 12:
        return dt.date(mes.year + 1, 1, 1)
    return dt.date(mes.year, mes.month + 1, 1)


# ------------------------------------------------------------------ leituras

def buscar_conta(conn, conta_id) -> dict:
    cid = validar_int(conta_id, "conta_id")
    cur = conn.cursor()
    cur.execute(
        "SELECT id, nome, tipo, saldo, ativa FROM contas WHERE id = %s", (cid,)
    )
    row = cur.fetchone()
    if not row:
        raise ErroRegra("CONTA_INEXISTENTE", f"conta {cid} não existe", 404)
    return {"id": row[0], "nome": row[1], "tipo": row[2],
            "saldo": float(row[3]), "ativa": row[4]}


def buscar_categoria(conn, categoria_id) -> dict:
    cid = validar_int(categoria_id, "categoria_id")
    cur = conn.cursor()
    cur.execute(
        "SELECT id, nome, tipo FROM categorias WHERE id = %s", (cid,)
    )
    row = cur.fetchone()
    if not row:
        raise ErroRegra("CATEGORIA_INEXISTENTE", f"categoria {cid} não existe", 404)
    return {"id": row[0], "nome": row[1], "tipo": row[2]}


# ------------------------------------------------------------------ escritas

def obter_ou_criar_conta(conn, nome, tipo, saldo_inicial=0) -> dict:
    cur = conn.cursor()
    cur.execute("SELECT id, saldo, saldo_inicial FROM contas WHERE nome = %s", (nome,))
    row = cur.fetchone()
    if row:
        return {"id": row[0], "nome": nome, "tipo": tipo,
                "saldo": float(row[1]), "saldo_inicial": float(row[2]),
                "reusado": True}
    return criar_conta(conn, nome, tipo, saldo_inicial)


def obter_ou_criar_categoria(conn, nome, tipo) -> dict:
    cur = conn.cursor()
    cur.execute("SELECT id, tipo FROM categorias WHERE nome = %s", (nome,))
    row = cur.fetchone()
    if row:
        return {"id": row[0], "nome": nome, "tipo": row[1], "reusado": True}
    return criar_categoria(conn, nome, tipo)


def criar_conta(conn, nome, tipo, saldo_inicial=0) -> dict:
    if not isinstance(nome, str) or nome.strip() == "":
        raise ErroRegra("PARAMETRO_INVALIDO", "nome de conta vazio")
    tipos = ("corrente", "poupanca", "cartao", "dinheiro", "investimento")
    if tipo not in tipos:
        raise ErroRegra("PARAMETRO_INVALIDO", f"tipo de conta inválido: {tipo!r} (use {tipos})")
    si = validar_numero(saldo_inicial, "saldo_inicial")
    if si < 0:
        raise ErroRegra("PARAMETRO_INVALIDO", f"saldo_inicial deve ser >= 0; recebido {si}")
    with transacao(conn):
        cur = conn.cursor()
        try:
            cur.execute(
                "INSERT INTO contas (nome, tipo, saldo_inicial, saldo) VALUES (%s, %s, %s, %s) RETURNING id",
                (nome.strip(), tipo, si, si),
            )
            novo = cur.fetchone()[0]
        except psycopg2.errors.UniqueViolation:
            raise ErroRegra("CONTA_DUPLICADA", f"conta '{nome.strip()}' já existe", 409)
    return {"id": novo, "nome": nome.strip(), "tipo": tipo,
            "saldo": si, "saldo_inicial": si}


def criar_categoria(conn, nome, tipo) -> dict:
    if not isinstance(nome, str) or nome.strip() == "":
        raise ErroRegra("PARAMETRO_INVALIDO", "nome de categoria vazio")
    if tipo not in ("receita", "despesa"):
        raise ErroRegra("PARAMETRO_INVALIDO", f"tipo de categoria inválido: {tipo!r}")
    with transacao(conn):
        cur = conn.cursor()
        try:
            cur.execute(
                "INSERT INTO categorias (nome, tipo) VALUES (%s, %s) RETURNING id",
                (nome.strip(), tipo),
            )
            novo = cur.fetchone()[0]
        except psycopg2.errors.UniqueViolation:
            raise ErroRegra("CATEGORIA_DUPLICADA", f"categoria '{nome.strip()}' já existe", 409)
    return {"id": novo, "nome": nome.strip(), "tipo": tipo}


def registrar_lancamento(conn, tipo, conta_id, categoria_id, valor, data,
                         quantidade=1, descricao=None) -> dict:
    """Receita/despesa: exige conta, categoria e data válidas; valor e
    quantidade > 0; despesa não pode deixar conta com saldo negativo."""
    if tipo not in ("receita", "despesa"):
        raise ErroRegra("PARAMETRO_INVALIDO",
                        f"tipo de lançamento inválido: {tipo!r} (use receita/despesa)")
    v = validar_positivo(valor, "valor")
    q = validar_positivo(quantidade, "quantidade", "QUANTIDADE_INVALIDA")
    d = validar_data(data)
    conta = buscar_conta(conn, conta_id)
    if categoria_id is None:
        raise ErroRegra("CATEGORIA_INEXISTENTE",
                        f"{tipo} exige categoria obrigatória", 400)
    cat = buscar_categoria(conn, categoria_id)
    if cat["tipo"] != tipo:
        raise ErroRegra("CATEGORIA_TIPO_INCOMPATIVEL",
                        f"categoria '{cat['nome']}' é de tipo '{cat['tipo']}', "
                        f"mas lançamento é '{tipo}'")
    if not conta["ativa"]:
        raise ErroRegra("CONTA_INATIVA", f"conta '{conta['nome']}' está inativa", 409)
    sinal = 1 if tipo == "receita" else -1
    if sinal < 0 and conta["saldo"] < v:
        raise ErroRegra("SALDO_INSUFICIENTE",
                        f"conta '{conta['nome']}' tem saldo {conta['saldo']}, "
                        f"insuficiente para despesa de {v}", 409)
    with transacao(conn):
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO lancamentos (tipo, conta_id, categoria_id, valor, quantidade, data, descricao) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (tipo, conta["id"], cat["id"], v, q, d, descricao),
        )
        novo_id = cur.fetchone()[0]
        cur.execute("UPDATE contas SET saldo = saldo + %s WHERE id = %s",
                    (sinal * v, conta["id"]))
    return {"id": novo_id, "tipo": tipo, "conta_id": conta["id"],
            "categoria_id": cat["id"], "valor": v, "quantidade": q,
            "data": d.isoformat(), "novo_saldo": conta["saldo"] + sinal * v}


registrar_despesa = registrar_lancamento  # mesmo caminho de regra


def transferir(conn, conta_origem_id, conta_destino_id, valor, data,
              descricao=None) -> dict:
    """Transferência em UMA transação: débito na origem + crédito no destino,
    valores iguais e positivos, mesma data, mesmo transfer_id nos dois
    lançamentos. Saldo de origem insuficiente => ROLLBACK e erro estruturado.
    Nunca update solto: os dois UPDATEs de saldo acontecem na mesma transação."""
    v = validar_positivo(valor, "valor")
    d = validar_data(data)
    oid = validar_int(conta_origem_id, "conta_origem_id")
    did = validar_int(conta_destino_id, "conta_destino_id")
    if oid == did:
        raise ErroRegra("CONTAS_IGUAIS",
                        "transferência exige contas distintas", 400)
    with transacao(conn):
        cur = conn.cursor()
        # trava as duas contas em ordem de id para evitar deadlock
        cur.execute(
            "SELECT id, nome, saldo, ativa FROM contas WHERE id IN (%s, %s) "
            "ORDER BY id FOR UPDATE",
            (oid, did),
        )
        rows = {r[0]: r for r in cur.fetchall()}
        if oid not in rows:
            raise ErroRegra("CONTA_INEXISTENTE", f"conta de origem {oid} não existe", 404)
        if did not in rows:
            raise ErroRegra("CONTA_INEXISTENTE", f"conta de destino {did} não existe", 404)
        o_nome, o_saldo = rows[oid][1], float(rows[oid][2])
        d_nome = rows[did][1]
        if not rows[oid][3] or not rows[did][3]:
            raise ErroRegra("CONTA_INATIVA", "conta inativa não participa de transferência", 409)
        if o_saldo < v:
            raise ErroRegra("SALDO_INSUFICIENTE",
                            f"conta de origem '{o_nome}' tem saldo {o_saldo}, "
                            f"insuficiente para transferir {v}", 409)
        cur.execute("SELECT nextval('transfer_seq')")
        tid = int(cur.fetchone()[0])
        cur.execute(
            "INSERT INTO lancamentos (tipo, conta_id, conta_destino_id, valor, quantidade, data, transfer_id, descricao) "
            "VALUES ('transferencia_saida', %s, %s, %s, 1, %s, %s, %s) RETURNING id",
            (oid, did, v, d, tid, descricao),
        )
        id_saida = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO lancamentos (tipo, conta_id, conta_destino_id, valor, quantidade, data, transfer_id, descricao) "
            "VALUES ('transferencia_entrada', %s, %s, %s, 1, %s, %s, %s) RETURNING id",
            (did, oid, v, d, tid, descricao),
        )
        id_entrada = cur.fetchone()[0]
        cur.execute("UPDATE contas SET saldo = saldo - %s WHERE id = %s", (v, oid))
        cur.execute("UPDATE contas SET saldo = saldo + %s WHERE id = %s", (v, did))
    return {"transfer_id": tid, "lancamento_saida_id": id_saida,
            "lancamento_entrada_id": id_entrada, "valor": v, "data": d.isoformat(),
            "origem": o_nome, "destino": d_nome}


# ------------------------------------------------------------------ relatório mensal

def fechar_mes(conn, mes) -> dict:
    """Invariante: soma(receitas) - soma(despesas) do mês == delta de saldo das
    contas no período. Divergência por conta => relatório 'não fecha' com diffs."""
    ini = validar_mes(mes)
    fim = _mes_seguinte(ini)
    cur = conn.cursor()
    cur.execute(
        "SELECT c.id, c.nome, c.saldo, c.saldo_inicial, "
        "  COALESCE(SUM(CASE WHEN l.data < %s THEN CASE "
        "    WHEN l.tipo IN ('receita','transferencia_entrada') THEN l.valor "
        "    WHEN l.tipo IN ('despesa','transferencia_saida') THEN -l.valor END END), 0), "
        "  COALESCE(SUM(CASE WHEN l.data >= %s AND l.data < %s THEN CASE "
        "    WHEN l.tipo IN ('receita','transferencia_entrada') THEN l.valor "
        "    WHEN l.tipo IN ('despesa','transferencia_saida') THEN -l.valor END END), 0), "
        "  COALESCE(SUM(CASE WHEN l.data >= %s AND l.data < %s AND l.tipo = 'receita' THEN l.valor END), 0), "
        "  COALESCE(SUM(CASE WHEN l.data >= %s AND l.data < %s AND l.tipo = 'despesa' THEN l.valor END), 0) "
        "FROM contas c LEFT JOIN lancamentos l ON l.conta_id = c.id "
        "GROUP BY c.id, c.nome, c.saldo, c.saldo_inicial ORDER BY c.id",
        (ini, ini, fim, ini, fim, ini, fim),
    )
    linhas = cur.fetchall()
    eps = 0.005
    contas = []
    divergencias = []
    total_receitas = total_despesas = 0.0
    soma_delta_registrado = soma_delta_calculado = 0.0
    for cid, nome, saldo, si, antes, no_periodo, rec, desp in linhas:
        saldo_fim_esperado = float(si) + float(antes) + float(no_periodo)
        diff = float(saldo) - saldo_fim_esperado
        contas.append({
            "conta_id": cid, "nome": nome,
            "receitas_mes": float(rec), "despesas_mes": float(desp),
            "delta_no_periodo": float(no_periodo),
            "saldo_registrado": float(saldo),
            "saldo_esperado": round(saldo_fim_esperado, 2),
        })
        if abs(diff) > eps:
            divergencias.append({
                "conta_id": cid, "nome": nome,
                "saldo_registrado": float(saldo),
                "saldo_esperado": round(saldo_fim_esperado, 2),
                "diff": round(diff, 2),
            })
        total_receitas += float(rec)
        total_despesas += float(desp)
        soma_delta_registrado += float(saldo) - float(si) - float(antes)
        soma_delta_calculado += float(no_periodo)
    resultado_mes = total_receitas - total_despesas
    # invariante global: receitas - despesas == delta de saldo das contas
    delta_global_divergente = abs(resultado_mes - soma_delta_registrado) > eps
    fechou = (not divergencias) and not delta_global_divergente
    return {
        "mes": ini.isoformat(),
        "receitas": round(total_receitas, 2),
        "despesas": round(total_despesas, 2),
        "resultado_mes": round(resultado_mes, 2),
        "delta_saldo_contas": round(soma_delta_registrado, 2),
        "fechou": fechou,
        "divergencias": divergencias,
        "contas": contas,
        "motivo": ("ok" if fechou else
                   "relatório não fecha: saldo registrado diverge dos lançamentos"),
    }


# ------------------------------------------------------------------ metas

def criar_meta(conn, categoria_id, mes, valor) -> dict:
    """Meta por categoria/mês. Valor inválido (<=0, não numérico, NaN, vazio)
    é rejeitado; meta duplicada para o mesmo par => 409."""
    v = validar_positivo(valor, "valor", "META_INVALIDA")
    m = validar_mes(mes)
    cat = buscar_categoria(conn, categoria_id)
    if cat["tipo"] != "despesa":
        raise ErroRegra("CATEGORIA_TIPO_INCOMPATIVEL",
                        f"meta só pode ser de categoria de despesa; "
                        f"'{cat['nome']}' é '{cat['tipo']}'")
    with transacao(conn):
        cur = conn.cursor()
        try:
            cur.execute(
                "INSERT INTO metas (categoria_id, mes, valor) VALUES (%s, %s, %s) RETURNING id",
                (cat["id"], m, v),
            )
            novo = cur.fetchone()[0]
        except psycopg2.errors.UniqueViolation:
            raise ErroRegra("META_DUPLICADA",
                            f"já existe meta para categoria {cat['id']} no mês {m}", 409)
    return {"id": novo, "categoria_id": cat["id"], "categoria": cat["nome"],
            "mes": m.isoformat(), "valor": v, "gasto": 0.0, "progresso_pct": 0.0}


def progresso_meta(conn, meta_id) -> dict:
    mid = validar_int(meta_id, "meta_id")
    cur = conn.cursor()
    cur.execute(
        "SELECT m.id, m.mes, m.valor, c.id, c.nome FROM metas m "
        "JOIN categorias c ON c.id = m.categoria_id WHERE m.id = %s",
        (mid,),
    )
    row = cur.fetchone()
    if not row:
        raise ErroRegra("META_INEXISTENTE", f"meta {mid} não existe", 404)
    mes = row[1]
    fim = _mes_seguinte(mes)
    cur.execute(
        "SELECT COALESCE(SUM(l.valor), 0) FROM lancamentos l "
        "WHERE l.tipo = 'despesa' AND l.categoria_id = %s "
        "AND l.data >= %s AND l.data < %s",
        (row[3], mes, fim),
    )
    gasto = float(cur.fetchone()[0])
    valor = float(row[2])
    return {
        "id": row[0], "mes": mes.isoformat(), "valor": valor,
        "categoria_id": row[3], "categoria": row[4],
        "gasto": round(gasto, 2),
        "progresso_pct": round(min(100.0, 100.0 * gasto / valor), 2),
        "ultrapassada": gasto > valor,
    }


def listar_metas(conn, mes=None) -> list:
    cur = conn.cursor()
    if mes is not None:
        m = validar_mes(mes)
        cur.execute(
            "SELECT id, categoria_id, mes, valor FROM metas WHERE mes = %s ORDER BY id",
            (m,),
        )
    else:
        cur.execute("SELECT id, categoria_id, mes, valor FROM metas ORDER BY id")
    out = []
    for r in cur.fetchall():
        out.append(progresso_meta(conn, r[0]))
    return out


# ------------------------------------------------------------------ filtros com paginação

def listar_lancamentos(conn, data_ini=None, data_fim=None, conta_id=None,
                       categoria_id=None, tipo=None, pagina=1, tamanho=20) -> dict:
    """Consultas por período/conta/categoria/tipo com paginação. SQL montado só
    com placeholders %s; cada parâmetro entra como valor parametrizado."""
    condicoes, params = [], []
    if data_ini is not None and str(data_ini) != "":
        condicoes.append("l.data >= %s")
        params.append(validar_data_filtro(data_ini))
    if data_fim is not None and str(data_fim) != "":
        condicoes.append("l.data <= %s")
        params.append(validar_data_filtro(data_fim))
    if conta_id is not None and str(conta_id) != "":
        condicoes.append("l.conta_id = %s")
        params.append(validar_int(conta_id, "conta_id"))
    if categoria_id is not None and str(categoria_id) != "":
        condicoes.append("l.categoria_id = %s")
        params.append(validar_int(categoria_id, "categoria_id"))
    if tipo is not None and str(tipo) != "":
        tipos_ok = ("receita", "despesa", "transferencia_saida", "transferencia_entrada")
        if tipo not in tipos_ok:
            raise ErroRegra("PARAMETRO_INVALIDO",
                            f"tipo inválido: {tipo!r} (use {tipos_ok})")
        condicoes.append("l.tipo = %s")
        params.append(tipo)
    where = (" WHERE " + " AND ".join(condicoes)) if condicoes else ""
    pg = validar_int(pagina, "pagina")
    ts = validar_int(tamanho, "tamanho")
    cur = conn.cursor()
    cur.execute(
        "SELECT COUNT(*) FROM lancamentos l" + where, tuple(params)
    )
    total = cur.fetchone()[0]
    cur.execute(
        "SELECT l.id, l.tipo, l.conta_id, c.nome, l.categoria_id, cat.nome, "
        "l.valor, l.quantidade, l.data, l.transfer_id, l.descricao "
        "FROM lancamentos l "
        "JOIN contas c ON c.id = l.conta_id "
        "LEFT JOIN categorias cat ON cat.id = l.categoria_id"
        + where + " ORDER BY l.data, l.id LIMIT %s OFFSET %s",
        tuple(params) + (ts, (pg - 1) * ts),
    )
    itens = [
        {"id": r[0], "tipo": r[1], "conta_id": r[2], "conta": r[3],
         "categoria_id": r[4], "categoria": r[5], "valor": float(r[6]),
         "quantidade": float(r[7]), "data": r[8].isoformat(),
         "transfer_id": r[9], "descricao": r[10]}
        for r in cur.fetchall()
    ]
    return {"total": total, "pagina": pg, "tamanho": ts,
            "paginas": (total + ts - 1) // ts, "itens": itens}
