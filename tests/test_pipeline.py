"""End-to-end tests: generate -> ingest -> build -> data tests (offline, SQLite)."""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import generate_data  # noqa: E402
import ingest  # noqa: E402
from sqlite_harness import Runner  # noqa: E402

START = date(2026, 11, 30)


def _days(n: int) -> list[str]:
    return [(START + timedelta(days=i)).isoformat() for i in range(n)]


@pytest.fixture()
def env(tmp_path):
    landing = tmp_path / "landing"
    for d in _days(8):
        generate_data.generate(date.fromisoformat(d), landing)
    db = str(tmp_path / "wh.db")
    return landing, db


def _load(landing, db, days):
    wh = ingest.Warehouse(db, engine="sqlite")
    for d in days:
        ingest.load_day(wh, landing, d)
    wh.con.close()


def _rows(runner: Runner, sql: str):
    return runner.con.execute(sql).fetchall()


def test_generator_is_deterministic(tmp_path):
    a = generate_data.generate(START, tmp_path / "a")
    b = generate_data.generate(START, tmp_path / "b")
    for name in ["caregivers.csv", "clients.csv", "authorizations.csv", "visits.csv"]:
        assert (a / name).read_text() == (b / name).read_text()


def test_ingest_is_idempotent(env):
    landing, db = env
    _load(landing, db, _days(2))
    _load(landing, db, _days(2))            # retry the same dates
    r = Runner(db)
    n_raw = _rows(r, "select count(*) from raw.visits")[0][0]
    expected = sum(len((landing / f"service_date={d}" / "visits.csv").read_text().splitlines()) - 1
                   for d in _days(2))
    assert n_raw == expected


def test_full_build_passes_all_data_tests(env):
    landing, db = env
    _load(landing, db, _days(8))
    r = Runner(db)
    counts = r.build(full_refresh=True)
    assert counts["fct_visits"] > 0
    failures = [(name, n) for name, n in r.run_tests() if n]
    assert failures == []


def test_silver_removes_duplicate_extract_rows(env):
    landing, db = env
    _load(landing, db, _days(8))
    r = Runner(db)
    r.build(full_refresh=True)
    raw = _rows(r, "select count(*), count(distinct visit_id) from raw.visits")[0]
    silver = _rows(r, "select count(*) from silver.slv_visits")[0][0]
    assert raw[0] > raw[1]                   # the extract really has duplicates
    assert silver == raw[1]


def test_incremental_run_matches_full_refresh(env, tmp_path):
    landing, db = env
    _load(landing, db, _days(5))
    r = Runner(db)
    r.build(full_refresh=True)
    _load(landing, db, _days(8)[5:])         # three new days arrive
    _load(landing, db, [_days(8)[2]])        # and an old day is re-delivered
    r.build()                                 # incremental
    inc = _rows(r, "select * from gold.fct_visits order by visit_id")

    db2 = str(tmp_path / "wh_full.db")
    _load(landing, db2, _days(8))
    r2 = Runner(db2)
    r2.build(full_refresh=True)
    full = _rows(r2, "select * from gold.fct_visits order by visit_id")
    assert inc == full


def test_visits_are_costed_at_rate_in_effect(env):
    landing, db = env
    _load(landing, db, _days(8))
    r = Runner(db)
    r.build(full_refresh=True)
    # For every caregiver with a pay change, visits before the change use the old rate.
    bad = _rows(r, """
        select f.visit_id
        from gold.fct_visits f
        join silver.slv_caregiver_history h
          on h.caregiver_id = f.caregiver_id
         and f.service_date >= h.valid_from
         and (h.valid_to is null or f.service_date < h.valid_to)
        where f.caregiver_rate_at_visit <> h.hourly_rate
    """)
    assert bad == []
    changes = _rows(r, "select count(*) from silver.slv_caregiver_history where not is_current")[0][0]
    assert changes > 0


def test_data_tests_catch_bad_rows(env):
    landing, db = env
    _load(landing, db, _days(2))
    r = Runner(db)
    r.con.execute("""
        insert into raw.visits (visit_id, client_id, caregiver_id, service_date, scheduled_start,
            scheduled_end, visit_status, clock_in, clock_out, clock_method, updated_at,
            _service_date, _batch_id, _source_file, _loaded_at)
        values ('VBAD', 'CL0001', 'CG0001', '2026-11-30', '2026-11-30 09:00:00',
            '2026-11-30 13:00:00', 'completed', '2026-11-30 12:00:00', '2026-11-30 10:00:00',
            'app_gps', '2026-11-30 23:00:00', '2026-11-30', 'x', 'x', '2026-11-30 23:59:00')
    """)
    r.con.commit()
    r.build(full_refresh=True)
    failed = {name for name, n in r.run_tests() if n}
    assert "expression_is_true:silver.slv_visits" in failed
