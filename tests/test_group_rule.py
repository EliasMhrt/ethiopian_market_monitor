import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from reports import SeriesFilter, rule


def fetch(conn, query):
    with conn.cursor() as cur:
        cur.execute(*query)
        return cur.fetchall()


def test_assigned_2025_rule_on_wfp_source(conn):
    rows = fetch(conn, rule(SeriesFilter(), 463, 3665))
    assert len(rows) == 1
    r = rows[0]
    assert str(r[0]) == "2025-11-01" and str(r[1]) == "2025-10-01"
    assert (float(r[2]), float(r[3]), float(r[4]), float(r[5])) == (1050, 1000, 1100, 1200)
    assert (r[6], r[7]) == ("fall", "rise")
    assert all(isinstance(x, int) for x in r[8:12])


def test_group_rule_edge_cases_in_test_snapshot(conn, test_snapshot):
    sid, ids = test_snapshot(
        "edge_tie_and_missing_month",
        [("2025-01", 100, 120), ("2025-02", 110, 115), ("2025-03", 110, 115),
         ("2025-04", 105, 125), ("2025-05", None, 130), ("2025-06", 115, 128)],
        market_a=88801, market_b=88802,
    )
    rows = fetch(conn, rule(SeriesFilter(snapshot_id=sid), 88801, 88802))
    assert [str(r[0]) for r in rows] == ["2025-02-01", "2025-04-01"]
    assert rows[0][8:12] == (ids[("2025-01", 88801)], ids[("2025-02", 88801)],
                             ids[("2025-01", 88802)], ids[("2025-02", 88802)])
    assert str(rows[1][0]) == "2025-04-01" and (rows[1][6], rows[1][7]) == ("fall", "rise")
