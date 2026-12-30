import argparse

from psycopg.errors import UniqueViolation

from db import connect
from import_csv import import_snapshot
from reports import SeriesFilter, changes, compare, coverage, history, rule


def add_series_args(parser):
    parser.add_argument("--start-month", default="2025-01")
    parser.add_argument("--end-month", default="2025-12")
    parser.add_argument("--commodity-id", type=int, default=151)
    parser.add_argument("--unit", default="KG")
    parser.add_argument("--pricetype", default="Retail")
    parser.add_argument("--currency", default="ETB")
    parser.add_argument("--priceflags", nargs="+", default=["actual"])


def series_from(args):
    return SeriesFilter(args.start_month, args.end_month, args.commodity_id,
                        args.unit, args.pricetype, args.currency, args.priceflags)


def fetch(sql, params):
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()


def print_rows(rows):
    for row in rows:
        print("\t".join("" if value is None else str(value) for value in row))


def show_flags(f):
    print("Series:", f.commodity_id, f.unit, f.pricetype, f.currency)
    print("Price flags included:", ", ".join(f.priceflags))
    print("Months:", f.start, "to", f.end, "(source snapshots only; is_test = FALSE)")


def queue():
    return fetch("""
        SELECT rc.case_id, rc.observation_id, rc.priority, rc.status,
               rc.opened_by, rc.created_at, rc.reason
        FROM review_case rc
        WHERE rc.status = 'open'
        ORDER BY CASE rc.priority WHEN 'high' THEN 0 ELSE 1 END,
                 rc.created_at ASC, rc.case_id ASC
    """, ())


def status():
    return fetch("SELECT * FROM review_status ORDER BY case_id", ())


def summary():
    return fetch("SELECT * FROM monthly_coffee_summary "
                 "ORDER BY month, market_id, commodity_id, unit, pricetype, currency, priceflag", ())


def file_case(observation_id, reason, priority, opened_by):
    with connect() as conn:
        with conn.cursor() as cur:
            try:
                with conn.transaction():
                    cur.execute(
                        "INSERT INTO review_case (observation_id, reason, priority, opened_by) "
                        "VALUES (%s,%s,%s,%s) RETURNING case_id",
                        (observation_id, reason, priority, opened_by),
                    )
                    return f"Created case_id: {cur.fetchone()[0]}"
            except UniqueViolation:
                cur.execute(
                    "SELECT case_id FROM review_case "
                    "WHERE observation_id = %s AND status = 'open'",
                    (observation_id,),
                )
                return f"Existing open case_id: {cur.fetchone()[0]}"


def resolve(case_id, decision, reason, reviewer):
    with connect() as conn:
        with conn.cursor() as cur:
            with conn.transaction():
                cur.execute(
                    "SELECT status FROM review_case WHERE case_id = %s FOR UPDATE",
                    (case_id,),
                )
                row = cur.fetchone()
                if row is None:
                    return f"Case not found: {case_id}"
                if row[0] != "open":
                    return f"Case already resolved: {case_id}"
                cur.execute(
                    "INSERT INTO review_decision (case_id, decision, reason, reviewer) "
                    "VALUES (%s,%s,%s,%s)",
                    (case_id, decision, reason, reviewer),
                )
                cur.execute(
                    "UPDATE review_case SET status = 'resolved', resolved_at = now() "
                    "WHERE case_id = %s",
                    (case_id,),
                )
                return f"Resolved case_id: {case_id}"


def main():
    parser = argparse.ArgumentParser(description="Ethiopian Market Price Monitor")
    sub = parser.add_subparsers(dest="command", required=True)

    imp = sub.add_parser("import")
    imp.add_argument("--markets", required=True)
    imp.add_argument("--prices", required=True)

    hist = sub.add_parser("history")
    hist.add_argument("--market-id", type=int, default=463)
    add_series_args(hist)

    cmp_parser = sub.add_parser("compare")
    cmp_parser.add_argument("--market-a-id", type=int, default=463)
    cmp_parser.add_argument("--market-b-id", type=int, default=3665)
    add_series_args(cmp_parser)

    chg = sub.add_parser("changes")
    chg.add_argument("--market-id", type=int, default=463)
    chg.add_argument("--threshold", type=float, default=0.10)
    add_series_args(chg)

    cov = sub.add_parser("coverage")
    cov.add_argument("--admin1")
    cov.add_argument("--market-ids", nargs="+", type=int)
    add_series_args(cov)

    rle = sub.add_parser("rule")
    rle.add_argument("--market-a-id", type=int, default=463)
    rle.add_argument("--market-b-id", type=int, default=3665)
    add_series_args(rle)

    sub.add_parser("queue")
    sub.add_parser("status")
    sub.add_parser("summary")

    fc = sub.add_parser("file-case")
    fc.add_argument("--observation-id", type=int, required=True)
    fc.add_argument("--reason", required=True)
    fc.add_argument("--priority", choices=("normal", "high"), default="normal")
    fc.add_argument("--opened-by", default="analyst")

    rs = sub.add_parser("resolve")
    rs.add_argument("--case-id", type=int, required=True)
    rs.add_argument("--decision", choices=("Keep", "Follow up", "Insufficient evidence"),
                    required=True)
    rs.add_argument("--reason", required=True)
    rs.add_argument("--reviewer", required=True)

    args = parser.parse_args()
    if args.command == "import":
        print(import_snapshot(args.markets, args.prices))
        return

    if args.command == "queue":
        print_rows(queue())
        return
    if args.command == "status":
        print_rows(status())
        return
    if args.command == "summary":
        print_rows(summary())
        return
    if args.command == "file-case":
        print(file_case(args.observation_id, args.reason, args.priority, args.opened_by))
        return
    if args.command == "resolve":
        print(resolve(args.case_id, args.decision, args.reason, args.reviewer))
        return

    f = series_from(args)
    show_flags(f)
    if args.command == "history":
        print_rows(fetch(*history(f, args.market_id)))
    elif args.command == "compare":
        sql, params, excluded_sql, excluded_params = compare(f, args.market_a_id, args.market_b_id)
        matched = fetch(sql, params)
        excluded = fetch(excluded_sql, excluded_params)
        print("Matched months:", len(matched))
        print_rows(matched)
        print("Excluded months (EXCEPT):")
        print_rows(excluded)
    elif args.command == "changes":
        print("Large-change threshold (absolute fraction):", args.threshold)
        print_rows(fetch(*changes(f, args.market_id, args.threshold)))
    elif args.command == "coverage":
        print_rows(fetch(*coverage(f, args.admin1, args.market_ids)))
    elif args.command == "rule":
        print_rows(fetch(*rule(f, args.market_a_id, args.market_b_id)))


if __name__ == "__main__":
    main()
