import os

import psycopg


def connect():
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        raise RuntimeError("Set DATABASE_URL, for example postgresql://user:pass@localhost:5432/market_price_db")
    return psycopg.connect(dsn)
