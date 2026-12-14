"""Regra 4: login com hash bcrypt, JWT com expiração, rota protegida.
Sem token válido => 401; rota de login não devolve segredo; hash nunca em log."""
import datetime as dt
import json
import logging

import jwt
import pytest

import auth
import config
import regras
from regras import ErroRegra


def _registro(client, email="demo@portfolio.local", senha="SenhaForte123!"):
    r = client.post("/auth/registro",
                    json={"email": email, "nome": "Demo", "senha": senha})
    return r


def _login(client, email="demo@portfolio.local", senha="SenhaForte123!"):
    return client.post("/auth/login", json={"email": email, "senha": senha})


def test_hash_bcrypt_armazenado_no_banco(client, conn):
    r = _registro(client)
    assert r.status_code == 201
    cur = conn.cursor()
    cur.execute("SELECT hash_password FROM usuarios WHERE email = %s",
                ("demo@portfolio.local",))
    h = cur.fetchone()[0]
    assert h.startswith("$2")  # formato bcrypt
    assert h != "SenhaForte123!"


def test_login_devolve_token_com_expiracao(client):
    _registro(client)
    r = _login(client)
    assert r.status_code == 200
    j = r.json()
    assert "token" in j and j["expira_em"]
    payload = jwt.decode(j["token"], config.JWT_SECRET, algorithms=["HS256"])
    assert payload["email"] == "demo@portfolio.local"
    assert payload["exp"] > dt.datetime.now(dt.timezone.utc).timestamp()


def test_login_nao_devolve_segredo(client):
    _registro(client)
    r = _login(client)
    corpo = json.dumps(r.json())
    assert "SenhaForte123!" not in corpo  # segredo não vaza
    # hash também não vaza: não há campo de hash na resposta
    assert "hash_password" not in corpo
    assert "$2" not in corpo


def test_hash_nunca_registrado_em_log(client, caplog):
    _registro(client)
    with caplog.at_level(logging.INFO):
        _login(client)
        _login(client, senha="senha-errada")
    texto = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "SenhaForte123!" not in texto
    assert "$2" not in texto  # hash não aparece em log


def test_rota_protegida_sem_token_401(client):
    r = client.get("/contas")
    assert r.status_code == 401
    assert r.json()["erro"]["codigo"] == "TOKEN_INVALIDO"


def test_rota_protegida_com_token_valido(client):
    _registro(client)
    token = _login(client).json()["token"]
    r = client.get("/contas",
                   headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200


def test_rota_protegida_com_token_forjado_401(client):
    falso = jwt.encode({"sub": 1, "exp": 9999999999}, "segredo-de-terceiro",
                       algorithm="HS256")
    r = client.get("/contas", headers={"Authorization": f"Bearer {falso}"})
    assert r.status_code == 401
    assert r.json()["erro"]["codigo"] == "TOKEN_INVALIDO"


def test_rota_protegida_com_token_expirado_401(client):
    expirado = jwt.encode({"sub": 1, "exp": 1000}, config.JWT_SECRET,
                          algorithm="HS256")
    r = client.get("/contas",
                   headers={"Authorization": f"Bearer {expirado}"})
    assert r.status_code == 401
    assert r.json()["erro"]["codigo"] == "TOKEN_EXPIRADO"


def test_login_senha_errada_401(client):
    _registro(client)
    r = _login(client, senha="senha-errada")
    assert r.status_code == 401
    assert r.json()["erro"]["codigo"] == "CREDENCIAIS_INVALIDAS"
