import argparse
import csv
import hashlib
from decimal import Decimal, InvalidOperation
from datetime import datetime
import json
from pathlib import Path

from db import connect


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def blank_to_null(value):
    if value is None or not value.strip():
        return None
    return value.strip()


def nullable_number(value):
    if value is None or not value.strip():
        return None
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise ValueError("malformed numeric value")
    if number < 0:
        raise ValueError("negative price")
    return number


def parse_date(value):
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            pass
    raise ValueError(f"invalid date: {value}")


def import_snapshot(markets_path, prices_path):
    checksum = sha256(prices_path)
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT snapshot_id FROM snapshot WHERE sha256 = %s", (checksum,))
            existing = cur.fetchone()

            loaded = duplicate = rejected = 0
            if existing:
                snapshot_id = existing[0]
            else:
                cur.execute(
                    "INSERT INTO snapshot (source_name, sha256) VALUES (%s, %s) RETURNING snapshot_id",
                    ("World Food Programme WFP Price Database", checksum),
                )
                snapshot_id = cur.fetchone()[0]

            cur.execute(
                "INSERT INTO import_log (snapshot_id, source_file, sha256, loaded_count, duplicate_count, rejected_count) "
                "VALUES (%s,%s,%s,0,0,0) RETURNING log_id",
                (snapshot_id, str(prices_path), checksum),
            )
            log_id = cur.fetchone()[0]

            with open(markets_path, newline="", encoding="utf-8-sig") as f:
                for row_number, row in enumerate(csv.DictReader(f), start=2):
                    try:
                        market_id = int(row["market_id"])
                        market_name = blank_to_null(row.get("market"))
                        countryiso3 = blank_to_null(row.get("countryiso3"))
                        if not market_name:
                            raise ValueError("missing required market field: market")
                        if not countryiso3:
                            raise ValueError("missing required market field: countryiso3")
                        latitude = nullable_number(row.get("latitude"))
                        longitude = nullable_number(row.get("longitude"))
                        cur.execute(
                            """INSERT INTO market
                            (market_id, market_name, countryiso3, admin1, admin2, latitude, longitude)
                            VALUES (%s,%s,%s,%s,%s,%s,%s)
                            ON CONFLICT (market_id) DO UPDATE SET
                            market_name=EXCLUDED.market_name,
                            countryiso3=EXCLUDED.countryiso3,
                            admin1=EXCLUDED.admin1,
                            admin2=EXCLUDED.admin2,
                            latitude=EXCLUDED.latitude,
                            longitude=EXCLUDED.longitude""",
                            (market_id, market_name, countryiso3,
                             blank_to_null(row.get("admin1")),
                             blank_to_null(row.get("admin2")), latitude, longitude),
                        )
                    except (KeyError, ValueError, TypeError, InvalidOperation) as exc:
                        rejected += 1
                        cur.execute(
                            "INSERT INTO import_rejection (log_id, source_row_number, raw_row, reason) "
                            "VALUES (%s,%s,%s,%s)",
                            (log_id, row_number, json.dumps(row), f"market: {exc}"),
                        )

            with open(prices_path, newline="", encoding="utf-8-sig") as f:
                for row_number, row in enumerate(csv.DictReader(f), start=2):
                    try:
                        for field in ("date", "market_id", "commodity_id", "unit",
                                      "priceflag", "pricetype", "currency"):
                            if not blank_to_null(row.get(field)):
                                raise ValueError(f"missing required field: {field}")
                        observation_date = parse_date(row["date"])
                        market_id = int(row["market_id"])
                        commodity_id = int(row["commodity_id"])
                        price = nullable_number(row.get("price"))
                        usdprice = nullable_number(row.get("usdprice"))

                        cur.execute("SELECT 1 FROM market WHERE market_id = %s", (market_id,))
                        if cur.fetchone() is None:
                            raise ValueError("missing market_id")

                        cur.execute(
                            "INSERT INTO commodity (commodity_id, commodity_name, category) "
                            "VALUES (%s,%s,%s) "
                            "ON CONFLICT (commodity_id) DO UPDATE SET "
                            "commodity_name=EXCLUDED.commodity_name, category=EXCLUDED.category",
                            (commodity_id, blank_to_null(row["commodity"]),
                             blank_to_null(row["category"])),
                        )
                        cur.execute(
                            """INSERT INTO observation
                            (snapshot_id, observation_date, market_id, commodity_id, unit,
                             priceflag, pricetype, currency, price, usdprice)
                            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                            ON CONFLICT DO NOTHING""",
                            (snapshot_id, observation_date, market_id, commodity_id,
                             blank_to_null(row["unit"]), blank_to_null(row["priceflag"]),
                             blank_to_null(row["pricetype"]), blank_to_null(row["currency"]),
                             price, usdprice),
                        )
                        if cur.rowcount:
                            loaded += 1
                        else:
                            duplicate += 1
                    except (KeyError, ValueError, TypeError, InvalidOperation) as exc:
                        rejected += 1
                        cur.execute(
                            "INSERT INTO import_rejection (log_id, source_row_number, raw_row, reason) "
                            "VALUES (%s,%s,%s,%s)",
                            (log_id, row_number, json.dumps(row), str(exc)),
                        )

            cur.execute(
                "UPDATE import_log SET loaded_count=%s, duplicate_count=%s, rejected_count=%s "
                "WHERE log_id=%s",
                (loaded, duplicate, rejected, log_id),
            )
            cur.execute("REFRESH MATERIALIZED VIEW monthly_coffee_summary")
            conn.commit()
            return {
                "snapshot_id": snapshot_id,
                "checksum": checksum,
                "loaded": loaded,
                "duplicates": duplicate,
                "rejected": rejected,
            }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--markets", required=True)
    parser.add_argument("--prices", required=True)
    args = parser.parse_args()
    print(import_snapshot(args.markets, args.prices))


if __name__ == "__main__":
    main()
