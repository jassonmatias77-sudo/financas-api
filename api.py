"""API FastAPI do sistema de finanças pessoais.

Todas as rotas protegidas exigem Bearer JWT; sem token válido => 401.
Erros de regra são devolvidos como {"erro": {"codigo", "motivo"}} com o status
adequado. A rota de login não devolve segredo; hash nunca vai para log.
"""
import logging

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from typing import Optional, Union

import auth
import banco
import config
import regras
from regras import ErroRegra

logging.basicConfig(level=logging.INFO)
app_logger = logging.getLogger("financas.api")
# nunca logar bodies de login/registro
app_logger.info("API iniciada")

app = FastAPI(
    title="Finanças Pessoais API",
    version="1.0.0",
    description=(
        "Coração do projeto: regras de negócio com constraints no banco, "
        "transferências transacionais, invariante de fechamento mensal, "
        "login JWT, filtros parametrizados com paginação e metas."
    ),
)


@app.exception_handler(ErroRegra)
async def erro_regra_handler(request: Request, exc: ErroRegra):
    return JSONResponse(status_code=exc.status, content=exc.corpo())


def obter_conn():
    conn = banco.conexao(config.SCHEMA)
    try:
        yield conn
    finally:
        conn.close()


def autenticar(authorization: Optional[str] = Header(None, description="Bearer <token> JWT")) -> dict:
    if authorization is None:
        raise ErroRegra("TOKEN_INVALIDO", "header Authorization ausente", 401)
    if not authorization.startswith("Bearer "):
        raise ErroRegra("TOKEN_INVALIDO", "header Authorization deve ser 'Bearer <token>'", 401)
    token = authorization[len("Bearer "):]
    return auth.validar_token(token)


# ------------------------------------------------------------------ schemas

class CorpoRegistro(BaseModel):
    email: str = Field(..., examples=["demo@portfolio.local"])
    nome: str = Field(..., examples=["Usuário Demo"])
    senha: str = Field(..., min_length=8, examples=["SenhaForte123!"])


class CorpoLogin(BaseModel):
    email: str = Field(..., examples=["demo@portfolio.local"])
    senha: str = Field(..., examples=["SenhaForte123!"])


class CorpoConta(BaseModel):
    nome: str
    tipo: str
    saldo_inicial: Union[int, float, str] = 0


class CorpoCategoria(BaseModel):
    nome: str
    tipo: str


class CorpoLancamento(BaseModel):
    tipo: str
    conta_id: int
    categoria_id: Optional[int] = None
    valor: Union[int, float, str, None] = None
    quantidade: Union[int, float, str, None] = 1
    data: str
    descricao: Optional[str] = None


class CorpoTransferencia(BaseModel):
    conta_origem_id: int
    conta_destino_id: int
    valor: Union[int, float, str, None] = None
    data: str
    descricao: Optional[str] = None


class CorpoMeta(BaseModel):
    categoria_id: int
    mes: str
    valor: Union[int, float, str, None] = None


# ------------------------------------------------------------------ rotas públicas

@app.post("/auth/registro", status_code=201, summary="Registra usuário com hash bcrypt",
          response_description="{id, email, nome} — sem segredo")
def registro(corpo: CorpoRegistro, conn=Depends(obter_conn)):
    return auth.registrar_usuario(conn, corpo.email, corpo.nome, corpo.senha)


@app.post("/auth/login", summary="Login: devolve JWT com expiração e dados públicos",
          response_description="{token, expira_em, usuario} — nunca o hash")
def login(corpo: CorpoLogin, conn=Depends(obter_conn)):
    return auth.login(conn, corpo.email, corpo.senha)


@app.get("/health", summary="Health check público")
def health():
    return {"ok": True, "schema": config.SCHEMA}


# ------------------------------------------------------------------ rotas protegidas

@app.get("/contas", summary="Lista contas", response_description="lista de contas")
def contas(conn=Depends(obter_conn), _=Depends(autenticar)):
    cur = conn.cursor()
    cur.execute("SELECT id, nome, tipo, saldo, ativa FROM contas ORDER BY id")
    return [
        {"id": r[0], "nome": r[1], "tipo": r[2], "saldo": float(r[3]), "ativa": r[4]}
        for r in cur.fetchall()
    ]


@app.post("/contas", status_code=201, summary="Cria conta (constraints CHECK no banco)")
def criar_conta(corpo: CorpoConta, conn=Depends(obter_conn), _=Depends(autenticar)):
    return regras.criar_conta(conn, corpo.nome, corpo.tipo, corpo.saldo_inicial)


@app.get("/categorias", summary="Lista categorias")
def categorias(conn=Depends(obter_conn), _=Depends(autenticar)):
    cur = conn.cursor()
    cur.execute("SELECT id, nome, tipo FROM categorias ORDER BY id")
    return [{"id": r[0], "nome": r[1], "tipo": r[2]} for r in cur.fetchall()]


@app.post("/categorias", status_code=201, summary="Cria categoria (CHECK tipo no banco)")
def criar_categoria(corpo: CorpoCategoria, conn=Depends(obter_conn), _=Depends(autenticar)):
    return regras.criar_categoria(conn, corpo.nome, corpo.tipo)


@app.post("/lancamentos", status_code=201,
          summary="Registra receita/despesa; valor e quantidade > 0, conta/categoria/data válidas")
def registrar_lancamento(corpo: CorpoLancamento, conn=Depends(obter_conn), _=Depends(autenticar)):
    return regras.registrar_lancamento(
        conn, corpo.tipo, corpo.conta_id, corpo.categoria_id,
        corpo.valor, corpo.data, corpo.quantidade, corpo.descricao,
    )


@app.get("/lancamentos",
         summary="Lançamentos com filtros por período/conta/categoria/tipo e paginação",
         description="SQL 100% parametrizado; parâmetros inteiros validados.")
def lancamentos(
    data_ini: Optional[str] = Query(None, description="YYYY-MM-DD"),
    data_fim: Optional[str] = Query(None, description="YYYY-MM-DD"),
    conta_id: Optional[str] = Query(None, description="id da conta (inteiro)"),
    categoria_id: Optional[str] = Query(None, description="id da categoria (inteiro)"),
    tipo: Optional[str] = Query(None, description="receita|despesa|transferencia_saida|transferencia_entrada"),
    pagina: Union[int, str] = Query(1),
    tamanho: Union[int, str] = Query(20),
    conn=Depends(obter_conn), _=Depends(autenticar),
):
    return regras.listar_lancamentos(
        conn, data_ini, data_fim, conta_id, categoria_id, tipo, pagina, tamanho
    )


@app.post("/transferencias", status_code=201,
          summary="Transferência em transação: débito+crédito com mesmo transfer_id",
          description="Saldo de origem insuficiente => rollback e 409 estruturado.")
def transferir(corpo: CorpoTransferencia, conn=Depends(obter_conn), _=Depends(autenticar)):
    r = regras.transferir(
        conn, corpo.conta_origem_id, corpo.conta_destino_id,
        corpo.valor, corpo.data, corpo.descricao,
    )
    return r


@app.post("/metas", status_code=201,
          summary="Cria meta por categoria/mês; valor inválido é rejeitado")
def criar_meta(corpo: CorpoMeta, conn=Depends(obter_conn), _=Depends(autenticar)):
    return regras.criar_meta(conn, corpo.categoria_id, corpo.mes, corpo.valor)


@app.get("/metas", summary="Metas com progresso (gasto do mês vs. valor)")
def metas(mes: Optional[str] = Query(None, description="YYYY-MM"),
          conn=Depends(obter_conn), _=Depends(autenticar)):
    return regras.listar_metas(conn, mes)


@app.get("/metas/{meta_id}", summary="Progresso de uma meta")
def meta(meta_id: int, conn=Depends(obter_conn), _=Depends(autenticar)):
    return regras.progresso_meta(conn, meta_id)


@app.get("/relatorio/mes",
         summary="Relatório mensal com invariante de fechamento",
         description="receitas - despesas do mês deve igualar o delta de saldo das contas; "
                     "divergência => 'fechou': false e lista de divergências.")
def relatorio_mensal(mes: str = Query(..., description="YYYY-MM"),
                     conn=Depends(obter_conn), _=Depends(autenticar)):
    r = regras.fechar_mes(conn, mes)
    app_logger.info("relatorio mes=%s fechou=%s", r["mes"], r["fechou"])
    return r
