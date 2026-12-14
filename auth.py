"""Autenticação: hash bcrypt (via lib bcrypt, não passlib) e JWT com expiração.

Regras de segurança:
- O hash bcrypt NUNCA sai em resposta de API e NUNCA é registrado em log.
- Rota de login devolve apenas token e dados públicos do usuário.
- Sem token válido (ausente, malformado, assinado por outro segredo, expirado)
  => 401 com erro estruturado.
"""
import datetime as dt
import logging

import bcrypt
import jwt

import config
from regras import ErroRegra

# Logger dedicado; a aplicação nunca loga segredo nem hash.
logger = logging.getLogger("financas.auth")


def hash_senha(senha: str) -> str:
    if not isinstance(senha, str) or senha.strip() == "":
        raise ErroRegra("SENHA_INVALIDA", "senha vazia")
    if len(senha) < 8:
        raise ErroRegra("SENHA_INVALIDA", "senha deve ter pelo menos 8 caracteres")
    return bcrypt.hashpw(senha.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verificar_senha(senha: str, hash_armazenado: str) -> bool:
    if not isinstance(senha, str):
        return False
    try:
        return bcrypt.checkpw(senha.encode("utf-8"), hash_armazenado.encode("utf-8"))
    except ValueError:
        return False


def registrar_usuario(conn, email, nome, senha) -> dict:
    if not isinstance(email, str) or "@" not in email:
        raise ErroRegra("EMAIL_INVALIDO", f"email inválido: {email!r}")
    if not isinstance(nome, str) or nome.strip() == "":
        raise ErroRegra("PARAMETRO_INVALIDO", "nome vazio")
    h = hash_senha(senha)
    with conn:  # transação: commit no fim, rollback em exceção
        cur = conn.cursor()
        try:
            cur.execute(
                "INSERT INTO usuarios (email, nome, hash_password) VALUES (%s, %s, %s) RETURNING id",
                (email.strip().lower(), nome.strip(), h),
            )
            uid = cur.fetchone()[0]
        except psycopg2_unique_violation():
            raise ErroRegra("USUARIO_EXISTENTE",
                            f"usuário para {email.strip().lower()} já existe", 409)
    # log apenas de evento público — nunca senha nem hash
    logger.info("usuario id=%s registrado", uid)
    return {"id": uid, "email": email.strip().lower(), "nome": nome.strip()}


def psycopg2_unique_violation():
    import psycopg2.errors
    return psycopg2.errors.UniqueViolation


def login(conn, email, senha) -> dict:
    """Devolve token + dados públicos. A senha e o hash NÃO vão para a resposta
    nem para o log."""
    if not isinstance(email, str) or not isinstance(senha, str):
        raise ErroRegra("CREDENCIAIS_INVALIDAS", "email e senha são obrigatórios", 401)
    cur = conn.cursor()
    cur.execute(
        "SELECT id, email, nome, hash_password FROM usuarios WHERE email = %s",
        (email.strip().lower(),),
    )
    row = cur.fetchone()
    if not row or not verificar_senha(senha, row[3]):
        # log sem credencial: só a tentativa pública
        logger.info("login negado para email=%s", email.strip().lower())
        raise ErroRegra("CREDENCIAIS_INVALIDAS",
                        "email ou senha inválidos", 401)
    exp = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=config.JWT_EXPIRE_SECONDS)
    token = jwt.encode(
        {"sub": str(row[0]), "email": row[1], "exp": exp},
        config.JWT_SECRET,
        algorithm="HS256",
    )
    logger.info("login ok usuario id=%s", row[0])
    return {
        "token": token,
        "expira_em": exp.isoformat(),
        "expira_segundos": config.JWT_EXPIRE_SECONDS,
        "usuario": {"id": row[0], "email": row[1], "nome": row[2]},
    }


def validar_token(token: str) -> dict:
    """Decodifica o JWT. Expirado ou inválido => ErroRegra 401 estruturado."""
    try:
        return jwt.decode(token, config.JWT_SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise ErroRegra("TOKEN_EXPIRADO", "token expirado; faça login novamente", 401)
    except jwt.InvalidTokenError:
        raise ErroRegra("TOKEN_INVALIDO", "token ausente, malformado ou assinado por segredo desconhecido", 401)
