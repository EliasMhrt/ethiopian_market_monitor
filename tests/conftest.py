import os

import psycopg
import pytest


def dsn_for(role=None):
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        pytest.skip("Set DATABASE_URL to a populated PostgreSQL database")
    if role is None:
        return dsn
    from urllib.parse import urlsplit, urlunsplit
    parts = urlsplit(dsn)
    creds = role + (f":{parts.password}" if parts.password else "")
    netloc = f"{creds}@{parts.hostname}"
    if parts.port:
        netloc += f":{parts.port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


@pytest.fixture
def conn():
    with psycopg.connect(dsn_for()) as c:
        yield c
        c.rollback()


def make_test_snapshot(conn, name, rows, market_a=463, market_b=3665, extra_rows=None):
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO snapshot (source_name, sha256, is_test) "
            "VALUES (%s, md5(%s), TRUE) RETURNING snapshot_id",
            (name, name),
        )
        snapshot_id = cur.fetchone()[0]
        for mid, mname, admin1 in ((market_a, "Test A", "Oromia"),
                                   (market_b, "Test B", "Oromia"),
                                   (99999, "Test Market", "Tigray")):
            cur.execute(
                "INSERT INTO market (market_id, market_name, countryiso3, admin1, admin2) "
                "VALUES (%s, %s, 'ETH', %s, 'Test') ON CONFLICT (market_id) DO NOTHING",
                (mid, mname, admin1),
            )
        cur.execute(
            "INSERT INTO commodity (commodity_id, commodity_name, category) "
            "VALUES (151, 'Coffee', 'coffee') ON CONFLICT (commodity_id) DO NOTHING"
        )
        ids = {}
        for month, price_a, price_b in rows:
            for market_id, price in ((market_a, price_a), (market_b, price_b)):
                if price is None:
                    continue
                cur.execute(
                    "INSERT INTO observation (snapshot_id, observation_date, market_id, "
                    "commodity_id, unit, priceflag, pricetype, currency, price) "
                    "VALUES (%s, %s, %s, 151, 'KG', 'actual', 'Retail', 'ETB', %s) "
                    "RETURNING observation_id",
                    (snapshot_id, f"{month}-15", market_id, price),
                )
                ids[(month, market_id)] = cur.fetchone()[0]
        for month, market_id, price, priceflag in (extra_rows or []):
            cur.execute(
                "INSERT INTO observation (snapshot_id, observation_date, market_id, "
                "commodity_id, unit, priceflag, pricetype, currency, price) "
                "VALUES (%s, %s, %s, 151, 'KG', %s, 'Retail', 'ETB', %s) "
                "RETURNING observation_id",
                (snapshot_id, f"{month}-15", market_id, priceflag, price),
            )
        conn.commit()
    return snapshot_id, ids


@pytest.fixture
def test_snapshot(conn):
    created = []

    def factory(name, rows, **kwargs):
        sid, ids = make_test_snapshot(conn, name, rows, **kwargs)
        created.append(sid)
        return sid, ids

    yield factory
    with conn.cursor() as cur:
        for sid in created:
            cur.execute(
                "DELETE FROM review_audit WHERE case_id IN "
                "(SELECT case_id FROM review_case WHERE observation_id IN "
                "(SELECT observation_id FROM observation WHERE snapshot_id = %s))", (sid,))
            cur.execute(
                "DELETE FROM review_decision WHERE case_id IN "
                "(SELECT case_id FROM review_case WHERE observation_id IN "
                "(SELECT observation_id FROM observation WHERE snapshot_id = %s))", (sid,))
            cur.execute(
                "DELETE FROM review_case WHERE observation_id IN "
                "(SELECT observation_id FROM observation WHERE snapshot_id = %s)", (sid,))
            cur.execute("DELETE FROM observation WHERE snapshot_id = %s", (sid,))
            cur.execute("DELETE FROM snapshot WHERE snapshot_id = %s", (sid,))
        cur.execute("DELETE FROM market WHERE market_id IN (88801, 88802, 99999) "
                    "AND NOT EXISTS (SELECT 1 FROM observation o WHERE o.market_id = market.market_id)")
        conn.commit()
