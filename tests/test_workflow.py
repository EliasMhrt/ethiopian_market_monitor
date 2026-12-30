import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
import pytest
from psycopg import IsolationLevel

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cli import file_case, queue
from conftest import dsn_for


def bin_name(name):
    return name + (".exe" if os.name == "nt" else "")


def pg_bin_dir():
    which = shutil.which(bin_name("pg_dump"))
    candidates = ([Path(which).parent] if which else [])
    candidates += [Path(r"C:\Program Files\PostgreSQL\17\bin"), Path("/usr/lib/postgresql/17/bin")]
    return next(str(p) for p in candidates if (p / bin_name("pg_dump")).exists())


def free_observation(conn, offset=0):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT o.observation_id FROM observation o "
            "JOIN snapshot s ON s.snapshot_id = o.snapshot_id AND s.is_test = FALSE "
            "WHERE o.commodity_id = 151 AND o.unit = 'KG' AND o.pricetype = 'Retail' "
            "AND o.currency = 'ETB' AND o.priceflag = 'actual' "
            "AND o.observation_date >= DATE '2025-01-01' AND o.observation_date < DATE '2026-01-01' "
            "AND NOT EXISTS (SELECT 1 FROM review_case rc WHERE rc.observation_id = o.observation_id) "
            "ORDER BY o.observation_id OFFSET %s LIMIT 1", (offset,))
        row = cur.fetchone()
        assert row is not None
        return row[0]


def any_observation_id():
    with psycopg.connect(dsn_for()) as c:
        with c.cursor() as cur:
            cur.execute("SELECT observation_id FROM observation ORDER BY observation_id LIMIT 1")
            return cur.fetchone()[0]


def cleanup_case(conn, case_id):
    with conn.cursor() as cur:
        cur.execute("DELETE FROM review_audit WHERE case_id=%s", (case_id,))
        cur.execute("DELETE FROM review_decision WHERE case_id=%s", (case_id,))
        cur.execute("DELETE FROM review_case WHERE case_id=%s", (case_id,))
        conn.commit()


def new_case(conn, observation_id):
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO review_case (observation_id, reason, priority, opened_by) "
            "VALUES (%s, 'verification', 'normal', 'tester') RETURNING case_id",
            (observation_id,),
        )
        case_id = cur.fetchone()[0]
        conn.commit()
    return case_id


def test_file_case_duplicate_open_case(conn):
    obs_id = free_observation(conn)
    case_id = None
    try:
        first = file_case(obs_id, "first filing", "high", "tester")
        assert first.startswith("Created case_id: ")
        case_id = int(first.rsplit(" ", 1)[1])
        duplicate = file_case(obs_id, "second filing", "normal", "tester2")
        assert duplicate == f"Existing open case_id: {case_id}"
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM review_case WHERE observation_id=%s", (obs_id,))
            assert cur.fetchone()[0] == 1
    finally:
        if case_id:
            cleanup_case(conn, case_id)


def test_queue_ordering(conn):
    obs = [free_observation(conn, i) for i in range(3)]
    case_ids = []
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO review_case (observation_id, reason, priority, opened_by, created_at) "
                        "VALUES (%s, 'old normal', 'normal', 't', now() - INTERVAL '2 days') "
                        "RETURNING case_id", (obs[0],))
            case_ids.append(cur.fetchone()[0])
            cur.execute("INSERT INTO review_case (observation_id, reason, priority, opened_by, created_at) "
                        "VALUES (%s, 'new normal', 'normal', 't', now()) RETURNING case_id", (obs[1],))
            case_ids.append(cur.fetchone()[0])
            cur.execute("INSERT INTO review_case (observation_id, reason, priority, opened_by, created_at) "
                        "VALUES (%s, 'high', 'high', 't', now() - INTERVAL '1 day') RETURNING case_id", (obs[2],))
            case_ids.append(cur.fetchone()[0])
            conn.commit()
        listed = [r[0] for r in queue() if r[0] in case_ids]
        assert listed == [case_ids[2], case_ids[0], case_ids[1]]
    finally:
        for cid in case_ids:
            cleanup_case(conn, cid)


def test_status_resolved_at_constraint_and_direct_sql_audit(conn):
    obs_id = free_observation(conn)
    case_id = new_case(conn, obs_id)
    try:
        with pytest.raises(psycopg.errors.CheckViolation):
            with conn.cursor() as cur:
                cur.execute("UPDATE review_case SET status='resolved' WHERE case_id=%s",
                            (case_id,))
        conn.rollback()
        with conn.cursor() as cur:
            cur.execute("UPDATE review_case SET status='resolved', resolved_at=now() "
                        "WHERE case_id=%s", (case_id,))
            cur.execute("SELECT action, reviewer FROM review_audit WHERE case_id=%s", (case_id,))
            assert cur.fetchall() == [("resolve", urlsplit(dsn_for()).username)]
        conn.commit()
    finally:
        cleanup_case(conn, case_id)


def test_concurrent_resolution_one_decision_one_audit(conn):
    obs_id = free_observation(conn)
    case_id = new_case(conn, obs_id)
    started = threading.Event()
    result = {}

    def second_session():
        with psycopg.connect(dsn_for()) as c2:
            c2.isolation_level = IsolationLevel.READ_COMMITTED
            with c2.cursor() as cur2:
                c2.commit()
                started.set()
                cur2.execute("SELECT status FROM review_case WHERE case_id=%s FOR UPDATE",
                             (case_id,))
                status = cur2.fetchone()[0]
                result["status"] = status
                if status == "open":
                    cur2.execute("INSERT INTO review_decision (case_id, decision, reason, reviewer) "
                                 "VALUES (%s, 'Follow up', 'second', 'reviewer2')", (case_id,))
                    cur2.execute("UPDATE review_case SET status='resolved', resolved_at=now() "
                                 "WHERE case_id=%s", (case_id,))
                    c2.commit()
                else:
                    c2.rollback()

    try:
        conn.isolation_level = IsolationLevel.READ_COMMITTED
        with conn.cursor() as cur:
            cur.execute("SELECT status FROM review_case WHERE case_id=%s FOR UPDATE", (case_id,))
            assert cur.fetchone()[0] == "open"
            t = threading.Thread(target=second_session)
            t.start()
            assert started.wait(5)
            cur.execute("INSERT INTO review_decision (case_id, decision, reason, reviewer) "
                        "VALUES (%s, 'Keep', 'first', 'reviewer1')", (case_id,))
            cur.execute("UPDATE review_case SET status='resolved', resolved_at=now() "
                        "WHERE case_id=%s", (case_id,))
            conn.commit()
        t.join(timeout=10)
        assert result["status"] == "resolved"
        with conn.cursor() as cur:
            cur.execute("SELECT decision, reviewer FROM review_decision WHERE case_id=%s",
                        (case_id,))
            assert cur.fetchall() == [("Keep", "reviewer1")]
            cur.execute("SELECT count(*) FROM review_audit WHERE case_id=%s", (case_id,))
            assert cur.fetchone()[0] == 1
    finally:
        cleanup_case(conn, case_id)


def test_rollback_after_write(conn):
    obs_id = free_observation(conn)
    case_id = new_case(conn, obs_id)
    try:
        with pytest.raises(RuntimeError):
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute("INSERT INTO review_decision (case_id, decision, reason, reviewer) "
                                "VALUES (%s, 'Keep', 'rollback', 'reviewer1')", (case_id,))
                    cur.execute("UPDATE review_case SET status='resolved', resolved_at=now() "
                                "WHERE case_id=%s", (case_id,))
                    raise RuntimeError("forced failure")
        with conn.cursor() as cur:
            cur.execute("SELECT status FROM review_case WHERE case_id=%s", (case_id,))
            assert cur.fetchone()[0] == "open"
            cur.execute("SELECT count(*) FROM review_decision WHERE case_id=%s", (case_id,))
            assert cur.fetchone()[0] == 0
            cur.execute("SELECT count(*) FROM review_audit WHERE case_id=%s", (case_id,))
            assert cur.fetchone()[0] == 0
    finally:
        cleanup_case(conn, case_id)


@pytest.mark.parametrize("role,statement,allowed", [
    ("analyst_login", "SELECT count(*) FROM monthly_coffee_summary", True),
    ("analyst_login", "INSERT INTO review_case (observation_id, reason, priority, opened_by) "
                      "VALUES ({obs}, 'x', 'normal', 'analyst')", False),
    ("analyst_login", "UPDATE observation SET price=1 WHERE observation_id={obs}", False),
    ("reviewer_login", "SELECT count(*) FROM review_case", True),
    ("reviewer_login", "UPDATE observation SET price=1 WHERE observation_id={obs}", False),
    ("reviewer_login", "DELETE FROM review_audit", False),
    ("reviewer_login", "UPDATE review_decision SET reason='x'", False),
    ("importer_login", "SELECT count(*) FROM observation", True),
    ("importer_login", "DELETE FROM review_case", False),
])
def test_role_access_control(role, statement, allowed):
    statement = statement.format(obs=any_observation_id())
    with psycopg.connect(dsn_for(role)) as conn:
        with conn.cursor() as cur:
            if allowed:
                cur.execute(statement)
                assert cur.fetchone() is not None
            else:
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    cur.execute(statement)


def test_dump_and_restore_matches(conn, tmp_path):
    bindir = pg_bin_dir()
    env = os.environ.copy()
    parts = urlsplit(dsn_for())
    env.update(PGHOST=parts.hostname or "localhost", PGPORT=str(parts.port or 5432),
               PGUSER=parts.username or "postgres")
    if parts.password:
        env["PGPASSWORD"] = parts.password
    db = parts.path.lstrip("/")
    restore_db = "market_price_restore_test"
    dump_file = tmp_path / "market_price_verify.dump"
    tables = ["market", "commodity", "snapshot", "observation",
              "review_case", "review_decision", "review_audit"]
    try:
        subprocess.run([str(Path(bindir) / bin_name("pg_dump")), "-Fc", db, "-f", str(dump_file)],
                       check=True, env=env, capture_output=True)
        subprocess.run([str(Path(bindir) / bin_name("dropdb")), "--if-exists", restore_db],
                       check=True, env=env, capture_output=True)
        subprocess.run([str(Path(bindir) / bin_name("createdb")), restore_db],
                       check=True, env=env, capture_output=True)
        subprocess.run([str(Path(bindir) / bin_name("pg_restore")), "-d", restore_db,
                        str(dump_file)], check=True, env=env, capture_output=True)
        history_sql = ("SELECT rc.case_id, rc.status, rd.decision, rd.reviewer "
                       "FROM review_case rc LEFT JOIN review_decision rd "
                       "ON rd.case_id = rc.case_id ORDER BY rc.case_id")
        with conn.cursor() as cur:
            src_counts = {t: (cur.execute(f"SELECT count(*) FROM {t}"), cur.fetchone()[0])[1]
                          for t in tables}
            cur.execute(history_sql)
            src_history = cur.fetchall()
        restore_dsn = dsn_for().rsplit("/", 1)[0] + "/" + restore_db
        with psycopg.connect(restore_dsn) as rconn:
            with rconn.cursor() as cur:
                for t in tables:
                    cur.execute(f"SELECT count(*) FROM {t}")
                    assert cur.fetchone()[0] == src_counts[t]
                cur.execute(history_sql)
                assert cur.fetchall() == src_history
    finally:
        subprocess.run([str(Path(bindir) / bin_name("dropdb")), "--if-exists", restore_db],
                       env=env, capture_output=True)
