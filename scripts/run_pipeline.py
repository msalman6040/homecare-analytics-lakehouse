"""Run the whole pipeline locally without Airflow.

    python scripts/run_pipeline.py --start 2026-11-30 --days 14

Generates and loads each day, then runs `dbt build` once and prints the
coaching worklist for the last day.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import generate_data  # noqa: E402
import ingest  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--start", default="2026-11-30")
    p.add_argument("--days", type=int, default=14)
    p.add_argument("--db", default=str(ROOT / "warehouse.duckdb"))
    a = p.parse_args()

    landing = ROOT / "data" / "landing"
    wh = ingest.Warehouse(a.db)
    if wh.engine != "duckdb":
        sys.exit("duckdb is not installed: pip install -r requirements.txt")
    days = [date.fromisoformat(a.start) + timedelta(days=i) for i in range(a.days)]
    for d in days:
        generate_data.generate(d, landing)
        counts = ingest.load_day(wh, landing, d.isoformat())
        print(f"loaded {d}: {counts}")
    wh.con.close()  # dbt needs the file lock

    env = {**os.environ, "WAREHOUSE_PATH": str(Path(a.db).resolve())}
    subprocess.run(["dbt", "build", "--profiles-dir", "."], cwd=ROOT / "dbt", env=env, check=True)
    subprocess.run([sys.executable, str(ROOT / "scripts" / "report.py"),
                    "--db", a.db, "--date", days[-1].isoformat()], check=True)


if __name__ == "__main__":
    main()
