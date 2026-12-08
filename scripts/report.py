"""Print the day's EVV coaching worklist from the gold layer.

Usage:
    python scripts/report.py --db warehouse.duckdb --date 2026-12-01
"""
from __future__ import annotations

import argparse

from ingest import Warehouse

QUERY = """
select
    d.caregiver_name,
    f.caregiver_id,
    f.completed_visits,
    f.evv_exceptions,
    f.manual_entries,
    f.missing_clock_outs,
    f.outside_geofence
from gold.fct_evv_compliance_daily f
join gold.dim_caregiver d on d.caregiver_id = f.caregiver_id
where f.service_date = {date_param} and f.evv_exceptions > 0
order by f.evv_exceptions desc, d.caregiver_name
limit 15
"""


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--db", default="warehouse.duckdb")
    p.add_argument("--date", required=True)
    a = p.parse_args()
    wh = Warehouse(a.db)
    if wh.engine == "sqlite":
        from pathlib import Path
        base = str(Path(a.db).with_suffix(""))
        for s in ("gold",):
            wh.con.execute(f"attach database '{base}_{s}.db' as {s}")
    date_param = "?" if wh.engine == "sqlite" else "cast(? as date)"
    rows = wh.con.execute(QUERY.format(date_param=date_param), [a.date]).fetchall()
    total = wh.con.execute(
        "select sum(completed_visits), sum(evv_compliant_visits) "
        f"from gold.fct_evv_compliance_daily where service_date = {date_param}", [a.date]).fetchone()
    done, ok = total if total and total[0] else (0, 0)
    rate = f"{ok / done:.1%}" if done else "n/a"
    print(f"EVV compliance {a.date}: {ok}/{done} completed visits verified ({rate})")
    print(f"{'caregiver':<22}{'id':<8}{'visits':>7}{'exceptions':>11}{'manual':>8}{'no_out':>8}{'geofence':>9}")
    for r in rows:
        print(f"{r[0]:<22}{r[1]:<8}{r[2]:>7}{r[3]:>11}{r[4]:>8}{r[5]:>8}{r[6]:>9}")


if __name__ == "__main__":
    main()
