import csv
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from import_csv import blank_to_null, import_snapshot, parse_date


MARKET_HEADER = ["market_id", "market", "countryiso3", "admin1", "admin2", "latitude", "longitude"]
PRICE_HEADER = ["date", "admin1", "admin2", "market", "market_id", "latitude", "longitude",
                "category", "commodity", "commodity_id", "unit", "priceflag",
                "pricetype", "currency", "price", "usdprice"]


def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def price_row(date, market_id, price, priceflag="actual"):
    return [date, "Oromia", "Bale", "M", market_id, "", "", "coffee",
            "Coffee", 151, "KG", priceflag, "Retail", "ETB", price, "1.00"]


def cleanup(conn, checksum):
    with conn.cursor() as cur:
        cur.execute("SELECT snapshot_id FROM snapshot WHERE sha256 = %s", (checksum,))
        row = cur.fetchone()
        if row is None:
            return
        sid = row[0]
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
        cur.execute("DELETE FROM import_rejection WHERE log_id IN "
                    "(SELECT log_id FROM import_log WHERE snapshot_id = %s)", (sid,))
        cur.execute("DELETE FROM import_log WHERE snapshot_id = %s", (sid,))
        cur.execute("DELETE FROM snapshot WHERE snapshot_id = %s", (sid,))
        cur.execute("DELETE FROM market WHERE market_id IN (88801, 88802) "
                    "AND NOT EXISTS (SELECT 1 FROM observation o WHERE o.market_id = market.market_id)")
        conn.commit()


def test_parse_date_accepts_both_snapshot_formats():
    assert str(parse_date("1/15/2025")) == "2025-01-15"
    assert str(parse_date("2025-01-15")) == "2025-01-15"
    with pytest.raises(ValueError):
        parse_date("not-a-date")
    assert blank_to_null("  ") is None
    assert blank_to_null("Oromia") == "Oromia"


def test_import_validation_and_idempotence(tmp_path, conn):
    markets = tmp_path / "markets.csv"
    prices = tmp_path / "prices.csv"
    write_csv(markets, MARKET_HEADER, [
        [88801, "Test Beddenno", "ETH", "Oromia", "Bale", "7.5", "40.0"],
        [88802, "Test Mechara", "ETH", "", "", "", ""],
        ["bad", "Broken", "ETH", "Oromia", "", "", ""],
        [88803, "", "ETH", "Oromia", "", "", ""],
    ])
    write_csv(prices, PRICE_HEADER, [
        price_row("1/15/2025", 88801, "400.00"),
        price_row("1/15/2025", 88801, "400.00"),
        price_row("2025-02-15", 88801, "420.00"),
        price_row("2025-02-15", 88802, "-5"),
        price_row("3/15/2025", 999999, "300"),
    ])
    result = import_snapshot(markets, prices)
    assert (result["loaded"], result["duplicates"], result["rejected"]) == (2, 1, 4)

    with conn.cursor() as cur:
        cur.execute("SELECT admin1, admin2, latitude FROM market WHERE market_id = 88802")
        assert cur.fetchone() == (None, None, None)
        cur.execute("SELECT reason FROM import_rejection ORDER BY rejection_id")
        reasons = [r[0] for r in cur.fetchall()]
        assert any("market:" in r for r in reasons)
        assert any("negative price" in r for r in reasons)
        assert any("missing market_id" in r for r in reasons)
        assert any("missing required market field: market" in r for r in reasons)
        cur.execute("SELECT rejected_count FROM import_log WHERE snapshot_id=%s",
                    (result["snapshot_id"],))
        assert cur.fetchone()[0] == len(reasons) == 4
        cur.execute("SELECT observation_id FROM observation "
                    "WHERE snapshot_id = %s AND market_id = 88801 ORDER BY observation_id",
                    (result["snapshot_id"],))
        obs_id = cur.fetchone()[0]
        cur.execute("INSERT INTO review_case (observation_id, reason, priority, opened_by) "
                    "VALUES (%s, 'check', 'high', 'tester') RETURNING case_id", (obs_id,))
        case_id = cur.fetchone()[0]
        cur.execute("INSERT INTO review_decision (case_id, decision, reason, reviewer) "
                    "VALUES (%s, 'Keep', 'ok', 'tester')", (case_id,))
        cur.execute("UPDATE review_case SET status='resolved', resolved_at=now() "
                    "WHERE case_id=%s", (case_id,))
        cur.execute("SELECT count(*) FROM review_audit WHERE case_id=%s", (case_id,))
        assert cur.fetchone()[0] == 1
        conn.commit()

    second = import_snapshot(markets, prices)
    assert (second["loaded"], second["duplicates"], second["rejected"]) == (0, 3, 4)
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM observation WHERE snapshot_id=%s",
                    (result["snapshot_id"],))
        assert cur.fetchone()[0] == 2
        cur.execute("SELECT status FROM review_case WHERE case_id=%s", (case_id,))
        assert cur.fetchone()[0] == "resolved"
        cur.execute("SELECT count(*) FROM review_decision WHERE case_id=%s", (case_id,))
        assert cur.fetchone()[0] == 1
        cur.execute("SELECT count(*) FROM review_audit WHERE case_id=%s", (case_id,))
        assert cur.fetchone()[0] == 1
    cleanup(conn, result["checksum"])
