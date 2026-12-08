"""Load one day of landed CSV extracts into the warehouse `raw` schema.

Design goals (the same ones a production loader needs):

* Idempotent  - re-loading a service date deletes that date's rows first, so a
                retry or a backfill never double counts.
* Replayable  - raw keeps every column as text exactly as received, plus load
                metadata (_batch_id, _source_file, _loaded_at), so any later
                model can be rebuilt from raw.
* Atomic      - each day loads inside one transaction; a failure leaves the
                previous state untouched.

The warehouse is DuckDB (warehouse.duckdb). If the duckdb package is not
installed the loader falls back to SQLite, which the offline tests use.

Usage:
    python scripts/ingest.py --date 2026-12-01 --landing data/landing --db warehouse.duckdb
"""
from __future__ import annotations

import argparse
import csv
import uuid
from datetime import datetime, timezone
from pathlib import Path

TABLES = ["caregivers", "clients", "authorizations", "visits"]
META_COLS = ["_service_date", "_batch_id", "_source_file", "_loaded_at"]


class Warehouse:
    """Tiny adapter so the loader runs on DuckDB or SQLite."""

    def __init__(self, path: str, engine: str | None = None):
        self.engine = engine or self._detect()
        if self.engine == "duckdb":
            import duckdb  # type: ignore
            self.con = duckdb.connect(path)
            self.con.execute("create schema if not exists raw")
            self.raw = "raw"
        else:
            import sqlite3
            self.con = sqlite3.connect(path)
            raw_path = str(Path(path).with_suffix("")) + "_raw.db"
            self.con.execute(f"attach database '{raw_path}' as raw")
            self.raw = "raw"

    @staticmethod
    def _detect() -> str:
        try:
            import duckdb  # noqa: F401
            return "duckdb"
        except ImportError:
            return "sqlite"

    def ensure_table(self, table: str, cols: list[str]) -> None:
        col_sql = ", ".join(f'"{c}" varchar' for c in cols + META_COLS)
        self.con.execute(f"create table if not exists {self.raw}.{table} ({col_sql})")
        existing = self.columns(table)
        for c in cols + META_COLS:          # tolerate new columns from the source
            if c not in existing:
                self.con.execute(f'alter table {self.raw}.{table} add column "{c}" varchar')

    def columns(self, table: str) -> list[str]:
        if self.engine == "duckdb":
            rows = self.con.execute(
                "select column_name from information_schema.columns "
                "where table_schema = 'raw' and table_name = ?", [table]).fetchall()
        else:
            rows = self.con.execute(f"pragma raw.table_info({table})").fetchall()
            rows = [(r[1],) for r in rows]
        return [r[0] for r in rows]


def load_day(wh: Warehouse, landing: Path, service_date: str) -> dict[str, int]:
    day_dir = landing / f"service_date={service_date}"
    if not day_dir.exists():
        raise FileNotFoundError(f"no landed files for {service_date}: {day_dir}")
    batch_id = uuid.uuid4().hex[:12]
    loaded_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")
    counts: dict[str, int] = {}
    wh.con.execute("begin")
    try:
        for table in TABLES:
            path = day_dir / f"{table}.csv"
            with path.open(newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                cols = list(reader.fieldnames or [])
                rows = [[r[c] if r[c] != "" else None for c in cols]
                        + [service_date, batch_id, str(path.as_posix()), loaded_at] for r in reader]
            wh.ensure_table(table, cols)
            wh.con.execute(f"delete from {wh.raw}.{table} where _service_date = ?", [service_date])
            names = ", ".join(f'"{c}"' for c in cols + META_COLS)
            marks = ", ".join("?" for _ in cols + META_COLS)
            wh.con.executemany(f"insert into {wh.raw}.{table} ({names}) values ({marks})", rows)
            counts[table] = len(rows)
        wh.con.execute("commit")
    except Exception:
        wh.con.execute("rollback")
        raise
    return counts


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--date", required=True)
    p.add_argument("--landing", default="data/landing")
    p.add_argument("--db", default="warehouse.duckdb")
    a = p.parse_args()
    wh = Warehouse(a.db)
    counts = load_day(wh, Path(a.landing), a.date)
    print(f"[{wh.engine}] loaded {a.date}: " + ", ".join(f"{k}={v}" for k, v in counts.items()))


if __name__ == "__main__":
    main()
