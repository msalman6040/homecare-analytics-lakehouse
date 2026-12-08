# Home Care Analytics Lakehouse

An end-to-end analytics pipeline for a home care agency, built with **Python, SQL, dbt, DuckDB and Airflow**, organized as a **medallion architecture** (bronze → silver → gold).

It turns the nightly scheduling and EVV (electronic visit verification) extract into reliable, tested data products that answer the questions a home care office actually asks every day:

- Which aides need EVV coaching today, and why (manual entry, missing clock-out, clocked in outside the client's home)?
- Which visits can be billed, and how many minutes?
- Are clients receiving the hours their payer authorized, or are we over-serving hours that won't be reimbursed?
- What did each visit cost in caregiver labor, at the pay rate **in effect on the visit date**?

I spent 10 years running home care and adult day operations in Brooklyn, including using HHAeXchange EVV data to cut clock-in/clock-out non-compliance across ~320 aides. This project rebuilds that kind of reporting as a production-style data pipeline. All data is synthetic.

## Architecture

```mermaid
flowchart LR
    A[EVV / scheduling<br/>nightly CSV extract] -->|generate_data.py| B[(landing/<br/>service_date=YYYY-MM-DD)]
    B -->|ingest.py<br/>idempotent, per-day| C[(raw<br/>text + load metadata)]
    C -->|dbt views| D[bronze<br/>typed, unfiltered]
    D -->|dbt tables| E[silver<br/>deduped, incremental,<br/>SCD2 history]
    E -->|dbt tables| F[gold<br/>facts, dims, marts]
    F --> G[EVV coaching worklist<br/>report.py / dashboard]
    H[Airflow DAG<br/>homecare_daily] -. orchestrates .-> B & C & F
```

| Layer | Models | What happens there |
|---|---|---|
| raw | `raw.visits`, `raw.caregivers`, `raw.clients`, `raw.authorizations` | Exactly what was received, as text, plus `_batch_id`, `_source_file`, `_loaded_at`. Re-loading a date replaces that date. |
| bronze | `brz_*` (views) | Types applied (`try_cast`), names standardized. No business rules, no filtering. |
| silver | `slv_visits` (incremental), `slv_clients`, `slv_authorizations`, `slv_caregiver_history` (SCD2) | Deduplication, derived durations, slowly changing caregiver history with business-date validity. |
| gold | `fct_visits`, `fct_evv_compliance_daily`, `agg_client_weekly_hours`, `dim_caregiver`, `dim_client` | Clear grain, documented metrics, ready for BI or self-serve SQL. |

## Data products (gold)

| Model | Grain | Key measures |
|---|---|---|
| `fct_visits` | one row per scheduled visit | `is_evv_compliant`, `evv_exception`, `minutes_late`, `clock_in_distance_m`, `billable_minutes`, `caregiver_rate_at_visit`, `caregiver_labor_cost` |
| `fct_evv_compliance_daily` | service date × caregiver | `evv_compliance_rate`, `manual_entries`, `missing_clock_outs`, `outside_geofence`, `late_arrivals` |
| `agg_client_weekly_hours` | client × week (Mon start) | `hours_billable` vs `weekly_hours_authorized`, `authorization_utilization`, `is_over_authorized` |
| `dim_caregiver`, `dim_client` | one row per entity | current attributes, weekly authorized hours |

### Metric definitions

- **EVV compliant visit**: completed, verified by app GPS or phone IVR, has clock-in and clock-out, and (for GPS) clocked in within `geofence_radius_m` (default 250 m) of the client's home. Manual entries need office review.
- **Billable minutes**: `min(worked, scheduled)` for EVV-compliant visits; otherwise 0.
- **EVV compliance rate**: compliant visits ÷ completed visits.
- **Authorization utilization**: billable hours ÷ weekly authorized hours.

Thresholds live in `dbt_project.yml` `vars`, so the business can change them without editing SQL.

## Design decisions

- **Idempotent, replayable loads.** `ingest.py` deletes and reloads a service date inside one transaction. Raw keeps every source column as text, so any downstream model can be rebuilt from raw.
- **Incremental silver with safe reruns.** `slv_visits` uses `delete+insert` on `visit_id` and re-reads the latest batch on purpose (`>=` on `_loaded_at`), because loads can share a timestamp. A test proves an incremental run produces exactly the same `fct_visits` as a full refresh, even when an old day is re-delivered.
- **Accurate history.** `slv_caregiver_history` builds SCD Type 2 versions from the daily roster extracts using business dates, not the time a job happened to run, so a backfill rebuilds the same history. `fct_visits` joins point-in-time on it, so a raise in December doesn't change the cost of November visits.
- **Deduplication.** The extract contains repeated rows (as real vendor files do); silver keeps the latest version per `visit_id`.
- **Tests as contracts.** Uniqueness and not-null on keys, relationships, accepted values, grain checks (`unique_combination`), row-level rules (`expression_is_true`: clock-out after clock-in, billable ≤ scheduled, only compliant visits billed) and a singular test that every completed visit is costed. `dbt build` stops downstream models when a test fails.
- **Backfills.** The Airflow DAG has `catchup=True` and `max_active_runs=1`, so `airflow dags backfill homecare_daily -s 2026-11-01 -e 2026-11-30` replays days in order with the same code path as a normal run.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# generate + load 14 days, dbt build (models + tests), print today's worklist
python scripts/run_pipeline.py --start 2026-11-30 --days 14
```

Or step by step:

```bash
python scripts/generate_data.py --date 2026-11-30 --days 14 --out data/landing
python scripts/ingest.py --date 2026-11-30 --landing data/landing --db warehouse.duckdb
cd dbt && WAREHOUSE_PATH=../warehouse.duckdb dbt build --profiles-dir .
python scripts/report.py --db warehouse.duckdb --date 2026-12-13
```

Example worklist output:

```
EVV compliance 2026-12-03: 56/64 completed visits verified (87.5%)
caregiver             id       visits exceptions  manual  no_out geofence
Carmen Johnson        CG0049        1          1       1       0        0
Grace Rodriguez       CG0105        2          1       0       1        0
Irina Johnson         CG0097        2          1       0       0        1
```

### Airflow

Point `HOMECARE_PROJECT_DIR` and `WAREHOUSE_PATH` at the project and drop `airflow/dags/homecare_daily.py` into your DAGs folder. Tasks: `extract_day → load_raw → dbt_build → publish_summary`, with retries and exponential backoff.

## Tests

```bash
pytest -q
```

`tests/test_pipeline.py` runs the full pipeline offline. `tests/sqlite_harness.py` is a small stand-in for `dbt build` on SQLite (renders the same models and runs the same tests), so the logic is checked even without DuckDB. The tests cover:

- generator determinism and loader idempotency (retrying a date doesn't double count)
- all dbt data tests passing on a 7–8 day build
- duplicates removed in silver
- **incremental run == full refresh**, including a re-delivered old day
- point-in-time pay rates on every visit
- data tests actually failing on a bad row (clock-out before clock-in)

CI (`.github/workflows/ci.yml`) runs the tests, loads 14 days into DuckDB, runs `dbt build`, reruns the incremental models and prints the worklist.

## Project layout

```
scripts/            generate_data.py, ingest.py, run_pipeline.py, report.py
dbt/
  models/bronze/    brz_* views + sources
  models/silver/    slv_* (incremental visits, SCD2 caregiver history)
  models/gold/      facts, dims, weekly hours mart, exposures
  macros/           cross-database helpers (DuckDB + SQLite)
  tests/            generic (expression_is_true, unique_combination) + singular tests
airflow/dags/       homecare_daily.py
tests/              pytest suite + SQLite harness
```

## Next steps

- Land raw as partitioned Parquet/Iceberg tables on S3 and query them from DuckDB or Trino.
- Add a source-freshness check and alerting to the DAG (`dbt source freshness`).
- Publish gold to a BI tool and add a semantic layer for the metrics above.
