import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from reports import SeriesFilter, changes, compare, coverage, history


def fetch(conn, query):
    with conn.cursor() as cur:
        cur.execute(*query)
        return cur.fetchall()


def test_reports_features_on_wfp_source(conn):
    f = SeriesFilter()
    cmp_sql, cmp_params, exc_sql, exc_params = compare(f, 463, 3665)
    matched = fetch(conn, (cmp_sql, cmp_params))
    excluded = fetch(conn, (exc_sql, exc_params))
    assert len(matched) == 12 and len(excluded) == 0
    assert [r[4] for r in matched].count(True) == 1
    hist = fetch(conn, history(f, 463))
    assert str(hist[0][0]) == "2025-01-01" and len(hist) == 12
    chg = fetch(conn, changes(f, 463, 0.10))
    assert all(float(r[0]) == 0.10 for r in chg)
    assert any(float(r[6]) == 0.125 for r in chg)


def test_coverage_and_excluded_months_in_test_snapshot(conn, test_snapshot):
    sid, _ = test_snapshot(
        "coverage_and_except",
        [("2025-01", 100, 120), ("2025-03", 110, 115)],
        market_a=88801, market_b=88802,
        extra_rows=[("2025-02", 88801, 500, "actual,aggregate")],
    )
    f = SeriesFilter(snapshot_id=sid)
    cmp_sql, cmp_params, exc_sql, exc_params = compare(f, 88801, 88802)
    assert len(fetch(conn, (cmp_sql, cmp_params))) == 2
    excluded = [str(r[0]) for r in fetch(conn, (exc_sql, exc_params))]
    assert "2025-02-01" in excluded and "2025-01-01" not in excluded and len(excluded) == 10
    cov = fetch(conn, coverage(f, admin1="Tigray", market_ids=[99999]))
    assert len(cov) == 1 and cov[0][0] == 99999 and cov[0][3] == 0
    f_all = SeriesFilter(priceflags=("actual", "actual,aggregate"), snapshot_id=sid)
    cov_multi = fetch(conn, coverage(f_all, admin1="Oromia", market_ids=[88801]))
    assert len(cov_multi) == 1 and cov_multi[0][3] == 3
    assert cov_multi[0][4] == 2 and cov_multi[0][5] == 1


def test_explain_analyze_before_and_after_index(conn):
    sql, params = changes(SeriesFilter(), 463, 0.10)
    explain = "EXPLAIN (ANALYZE, BUFFERS) " + sql
    with conn.cursor() as cur:
        cur.execute(sql, params)
        before_rows = cur.fetchall()
        cur.execute("DROP INDEX IF EXISTS observation_report_idx")
        cur.execute(explain, params)
        before_plan = "\n".join(r[0] for r in cur.fetchall())
        cur.execute(
            "CREATE INDEX observation_report_idx ON observation "
            "(observation_date, market_id, commodity_id, unit, pricetype, currency, priceflag)")
        cur.execute("ANALYZE observation")
        cur.execute(explain, params)
        after_plan = "\n".join(r[0] for r in cur.fetchall())
        cur.execute(sql, params)
        after_rows = cur.fetchall()
    assert before_rows == after_rows
    assert "Execution Time" in before_plan and "Execution Time" in after_plan
