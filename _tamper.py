"""Simula o 'update solto' proibido (Regra 2) no schema financas para o teste
de 'não fecha' da API. on = +100 na conta 1; off = restaura."""
import sys

import config
import psycopg2

conn = psycopg2.connect(host=config.DB_HOST, port=config.DB_PORT,
                        dbname=config.DB_NAME, user=config.DB_USER,
                        password=config.DB_PASSWORD)
cur = conn.cursor()
cur.execute("SET search_path TO financas, public")
if sys.argv[1] == "on":
    cur.execute("UPDATE contas SET saldo = saldo + 100 WHERE id = 1")
    conn.commit()
    print("tamper +100 aplicado na conta 1 (update solto, proibido pela Regra 2)")
else:
    cur.execute("UPDATE contas SET saldo = saldo - 100 WHERE id = 1")
    conn.commit()
    print("tamper restaurado (saldo volta a bater com lançamentos)")
conn.close()
