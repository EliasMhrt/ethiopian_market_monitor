# Ethiopian Market Price Monitor

Section B, Group 1 project for CS2030 (Fall 2026).

Assigned series: Coffee (`commodity_id = 151`), `KG`, `Retail`, `ETB`, `priceflag = 'actual'`,
January–December 2025, Beddenno (`463`) and Mechara (`3665`). Group rule: consecutive months in
which one market's price rises while the other market's price falls, requiring all four prices.

## Data snapshot

The CSV files are intentionally not included in this repository. Use the course-provided
`wfp_markets_eth.csv` and `wfp_food_prices_eth.csv` files to reproduce the reported results; keep
them outside the repository. The market file used for verification has 327 rows and SHA-256
`29fa06eb154939881f9e84990fbad54b15bebd75b55b36c62bcb68393e39880e`. The price file used for
verification has 66,125 rows through September 2026 and SHA-256
`47fb2971195212d4628525ae490c3ba5b3ca6fddcf3fba2f668d9ef7524cb11c`. Its date strings use
`M/D/YYYY`; the importer also accepts `YYYY-MM-DD`.

The assigned 2025 series has 24 observations across the two markets and one opposing-movement
match from October to November. Public WFP downloads can change over time, so use the course
snapshot and verify its checksum when reproducing these results. Blank optional fields remain
`NULL`; missing prices are never inferred or converted to zero.

## Setup from an empty database

Requirements: Python 3.11+, PostgreSQL 15+ (17 tested), and the packages in `requirements.txt`.

```powershell
cd .\ethiopian_market_monitor
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
createdb -h 127.0.0.1 -U postgres market_price_db
foreach ($f in @('01_schema.sql','02_review.sql','03_trigger.sql','04_reports.sql','05_indexes.sql','06_roles.sql')) {
    psql -h 127.0.0.1 -U postgres -d market_price_db -v ON_ERROR_STOP=1 -f "sql\$f"
}
$markets = Read-Host "Full path to the course wfp_markets_eth.csv"
$prices = Read-Host "Full path to the course wfp_food_prices_eth.csv"
$env:DATABASE_URL="postgresql://importer_login:YOUR_PASSWORD@127.0.0.1:5432/market_price_db"
python .\src\import_csv.py --markets $markets --prices $prices
```

The SQL creates `analyst_login`, `reviewer_login`, and `importer_login` without passwords. Set each
role's password locally (never commit credentials), or configure PostgreSQL to trust local
connections. For password-authenticated local testing, choose one local password and set it for
the database roles; the tests reuse the password in `DATABASE_URL` when connecting as each project
role:

```powershell
psql -h 127.0.0.1 -U postgres -d market_price_db -c "ALTER ROLE postgres PASSWORD 'YOUR_PASSWORD';"
psql -h 127.0.0.1 -U postgres -d market_price_db -c "ALTER ROLE analyst_login PASSWORD 'YOUR_PASSWORD';"
psql -h 127.0.0.1 -U postgres -d market_price_db -c "ALTER ROLE reviewer_login PASSWORD 'YOUR_PASSWORD';"
psql -h 127.0.0.1 -U postgres -d market_price_db -c "ALTER ROLE importer_login PASSWORD 'YOUR_PASSWORD';"
```

Replace the placeholder locally and never commit the password. Use an untracked `.env` file if
preferred.

## CLI examples

```powershell
$env:DATABASE_URL="postgresql://analyst_login:YOUR_PASSWORD@127.0.0.1:5432/market_price_db"
python .\src\cli.py history --market-id 463
python .\src\cli.py compare --market-a-id 463 --market-b-id 3665
python .\src\cli.py compare --priceflags actual actual,aggregate
python .\src\cli.py changes --market-id 463 --threshold 0.10
python .\src\cli.py coverage --admin1 Oromia --priceflags actual actual,aggregate
python .\src\cli.py rule
python .\src\cli.py summary
python .\src\cli.py queue
python .\src\cli.py status

$env:DATABASE_URL="postgresql://reviewer_login:YOUR_PASSWORD@127.0.0.1:5432/market_price_db"
python .\src\cli.py file-case --observation-id 55127 --reason "Oct-Nov 2025 opposing movement" --priority high --opened-by reviewer_login
python .\src\cli.py resolve --case-id 1 --decision Keep --reason "Confirmed WFP source price" --reviewer reviewer_login
```

Every report accepts `--start-month`, `--end-month`, `--commodity-id`, `--unit`, `--pricetype`,
`--currency` and `--priceflags`, prints the included price flags, and excludes `snapshot.is_test = TRUE`.
`compare` prints matched-month count and EXCLUDED months via `EXCEPT` plus the integrated
`rule_match` flag and `observation_id`s; `changes` prints the threshold, both months/prices,
change and `observation_id`s; `coverage` includes zero-coverage markets and per-flag counts;
`rule` prints all four `observation_id`s behind the match; `history` shows review status/decisions.

## Tests

```powershell
$env:DATABASE_URL="postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/market_price_db"
python -m pytest -q
```

The test suite requires a populated PostgreSQL database and login access for the project roles.
Set the `DATABASE_URL` password to a value that also works for the project login roles, or use
local trust authentication. The 22 tests cover duplicate/invalid import and repeat-import
preservation, 2025 WFP rule + synthetic `is_test = TRUE` tie/missing-month edge cases, EXCEPT and
coverage, `EXPLAIN (ANALYZE, BUFFERS)` before/after `observation_report_idx`, one-open-case
protection, queue ordering, `SELECT … FOR UPDATE` concurrency (READ COMMITTED), mid-transaction
rollback, direct-SQL audit trigger, role denials, and `pg_dump`/`pg_restore` comparison.

## Backup and restore

```powershell
pg_dump -Fc -U postgres -d market_price_db -f market_price_db.dump
createdb -U postgres market_price_restore_test
pg_restore -U postgres -d market_price_restore_test market_price_db.dump
psql -U postgres -d market_price_db -c "SELECT count(*) FROM observation;"
psql -U postgres -d market_price_restore_test -c "SELECT count(*) FROM observation;"
```

Both databases return 66,125 observations and identical `review_case`/`review_decision` history.

## Assigned contributions and test evidence

These are the group's contribution assignments; each student should verify that their row
accurately describes their work and can explain the listed test evidence.

| Student | Student ID | Assigned database contribution | Verification test |
| --- | --- | --- | --- |
| Fenet Kassa | SIT-ST-2029-00244 | Schema, natural-key constraints, `status`/`resolved_at` sync, ERD and normalization | `tests/test_import.py::test_import_validation_and_idempotence`, `tests/test_workflow.py::test_status_resolved_at_constraint_and_direct_sql_audit` |
| Elias Mihret | SIT-ST-2029-00016 | Repeatable import, rejection logging, broadened materialized view, parameterized reports | `tests/test_reports.py::test_reports_features_on_wfp_source`, `test_explain_analyze_before_and_after_index` |
| Yosef Berhe | SIT-ST-2029-00136 | Assigned 2025 group rule, `EXCEPT` excluded months, `is_test` edge-case fixture | `tests/test_group_rule.py::test_assigned_2025_rule_on_wfp_source`, `test_group_rule_edge_cases_in_test_snapshot` |
| Ifanus Mulatu | SIT-ST-2029-00117 | `SECURITY DEFINER` audit trigger, review queue, and atomic `FOR UPDATE` resolution | `tests/test_workflow.py::test_file_case_duplicate_open_case`, `test_queue_ordering`, `test_concurrent_resolution_one_decision_one_audit`, `test_rollback_after_write` |
| Bezawit Andualem | SIT-ST-2029-00055 | Database roles, permission grants, and `EXPLAIN (ANALYZE, BUFFERS)` performance evidence | `tests/test_workflow.py::test_role_access_control`, `tests/test_reports.py::test_explain_analyze_before_and_after_index` |
| Biruktawit Habite | SIT-ST-2029-00014 | Backup/restore recovery workflow, data-source provenance, and report/repository integration | `tests/test_workflow.py::test_dump_and_restore_matches`, README and report evidence review |

## Sources and libraries

* World Food Programme (WFP), WFP Price Database via the Humanitarian Data Exchange (HDX),
  *Ethiopia Food Prices*: https://data.humdata.org/dataset/wfp-food-prices-for-ethiopia
  (Ethiopia food-price and market-directory CSV resources).
* License: **Creative Commons Attribution 3.0 IGO (CC BY 3.0 IGO)** —
  https://creativecommons.org/licenses/by/3.0/igo/legalcode. Credit WFP and identify changes to
  derived data; the course price CSV used for verification has reformatted date strings.
* External Python libraries: `psycopg[binary]==3.2.*`, `pytest==8.*`. Report typesetting:
  `reportlab`.
