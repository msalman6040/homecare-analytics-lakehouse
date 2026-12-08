"""Daily home care analytics pipeline.

One DAG run per service date ({{ ds }}):

    extract_day -> load_raw -> dbt_build -> publish_summary

* catchup=True + max_active_runs=1: a backfill is just
  `airflow dags backfill homecare_daily -s 2026-11-01 -e 2026-11-30`,
  replayed one day at a time in order.
* Every step is idempotent for its date (the loader deletes that date before
  inserting; slv_visits is delete+insert on visit_id), so retries and reruns
  never double count.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.bash import BashOperator

PROJECT = os.environ.get("HOMECARE_PROJECT_DIR", "/opt/airflow/homecare-analytics-lakehouse")
WAREHOUSE = os.environ.get("WAREHOUSE_PATH", f"{PROJECT}/warehouse.duckdb")
DBT = f"cd {PROJECT}/dbt && WAREHOUSE_PATH={WAREHOUSE} dbt"

default_args = {
    "owner": "data",
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
    "retry_exponential_backoff": True,
}

with DAG(
    dag_id="homecare_daily",
    description="EVV visits -> raw -> bronze/silver/gold with dbt",
    start_date=datetime(2026, 11, 1),
    schedule="30 2 * * *",          # 02:30 daily, after the nightly EVV extract
    catchup=True,
    max_active_runs=1,
    default_args=default_args,
    tags=["homecare", "dbt", "duckdb"],
) as dag:

    extract_day = BashOperator(
        task_id="extract_day",
        # In production this would pull from the EVV vendor's SFTP/API; here we
        # generate the same files deterministically for the run's date.
        bash_command=f"python {PROJECT}/scripts/generate_data.py --date {{{{ ds }}}} --out {PROJECT}/data/landing",
    )

    load_raw = BashOperator(
        task_id="load_raw",
        bash_command=(f"python {PROJECT}/scripts/ingest.py --date {{{{ ds }}}} "
                      f"--landing {PROJECT}/data/landing --db {WAREHOUSE}"),
    )

    dbt_build = BashOperator(
        task_id="dbt_build",
        # build = run + test in DAG order; a failing test stops downstream models.
        bash_command=f"{DBT} build --profiles-dir .",
    )

    publish_summary = BashOperator(
        task_id="publish_summary",
        bash_command=f"python {PROJECT}/scripts/report.py --db {WAREHOUSE} --date {{{{ ds }}}}",
    )

    extract_day >> load_raw >> dbt_build >> publish_summary
