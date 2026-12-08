"""Generate synthetic home care operations data for one service day.

Produces raw CSV extracts that look like what a home care agency pulls each
night from its scheduling / EVV (electronic visit verification) system:

    caregivers.csv       one row per aide (with occasional attribute changes)
    clients.csv          one row per client
    authorizations.csv   payer-authorized weekly hours per client
    visits.csv           scheduled visits with EVV clock-in / clock-out

Everything is fake. The generator is deterministic for a given service date
and seed, so re-running a day produces identical files (needed for replayable
pipelines and backfills).

Usage:
    python scripts/generate_data.py --date 2026-12-01 --out data/landing
"""
from __future__ import annotations

import argparse
import csv
import random
from datetime import date, datetime, timedelta
from pathlib import Path

FIRST = ["Maria", "Ana", "Rosa", "Fatima", "Aisha", "Grace", "Olga", "Mei", "Joy",
         "Carmen", "Lucia", "Nadia", "Esther", "Patience", "Yolanda", "Irina"]
LAST = ["Garcia", "Rodriguez", "Khan", "Ali", "Chen", "Johnson", "Okafor", "Ivanova",
        "Lopez", "Martinez", "Hussain", "Williams", "Cohen", "Diaz", "Mensah", "Park"]
BOROUGHS = {  # rough borough centers (lat, lon)
    "Brooklyn": (40.650, -73.950),
    "Queens": (40.728, -73.794),
    "Manhattan": (40.783, -73.971),
    "Bronx": (40.845, -73.865),
}
LANGUAGES = ["English", "Spanish", "Russian", "Mandarin", "Urdu", "Haitian Creole"]
PAYERS = ["Medicaid MLTC", "Medicaid FFS", "Private Pay"]
START_HOURS = [7, 8, 9, 10, 12, 14]

N_CAREGIVERS = 120
N_CLIENTS = 90


def _rng(seed: int, *parts) -> random.Random:
    return random.Random(f"{seed}|" + "|".join(str(p) for p in parts))


def caregivers(seed: int, service_date: date) -> list[dict]:
    rows = []
    for i in range(1, N_CAREGIVERS + 1):
        r = _rng(seed, "cg", i)
        borough = r.choice(list(BOROUGHS))
        hired = date(2018, 1, 1) + timedelta(days=r.randint(0, 2900))
        # ~15% of aides get a raise on a fixed date; the SCD2 history in silver
        # must cost visits before that date at the old rate.
        raise_on = date(2026, 11, 15) + timedelta(days=r.randint(0, 45))
        got_raise = r.random() < 0.15 and service_date >= raise_on
        rate = round(18.55 + r.choice([0, 0.5, 1.0, 1.5]) + (0.75 if got_raise else 0), 2)
        rows.append({
            "caregiver_id": f"CG{i:04d}",
            "first_name": r.choice(FIRST),
            "last_name": r.choice(LAST),
            "home_borough": borough,
            "primary_language": r.choice(LANGUAGES),
            "hourly_rate": f"{rate:.2f}",
            "hire_date": hired.isoformat(),
            "status": "active" if r.random() > 0.05 else "inactive",
            "updated_at": f"{service_date.isoformat()} 01:00:00",
        })
    return rows


def clients(seed: int) -> list[dict]:
    rows = []
    for i in range(1, N_CLIENTS + 1):
        r = _rng(seed, "cl", i)
        borough = r.choice(list(BOROUGHS))
        lat, lon = BOROUGHS[borough]
        rows.append({
            "client_id": f"CL{i:04d}",
            "borough": borough,
            "preferred_language": r.choice(LANGUAGES),
            "payer": r.choice(PAYERS),
            "home_lat": f"{lat + r.uniform(-0.03, 0.03):.5f}",
            "home_lon": f"{lon + r.uniform(-0.03, 0.03):.5f}",
            "admission_date": (date(2020, 1, 1) + timedelta(days=r.randint(0, 2000))).isoformat(),
        })
    return rows


def authorizations(seed: int, client_rows: list[dict]) -> list[dict]:
    rows = []
    for c in client_rows:
        r = _rng(seed, "auth", c["client_id"])
        rows.append({
            "authorization_id": f"AU{c['client_id'][2:]}",
            "client_id": c["client_id"],
            "payer": c["payer"],
            "weekly_hours_authorized": r.choice([12, 20, 28, 35, 42, 56]),
            "start_date": "2026-01-01",
            "end_date": "2026-12-31",
        })
    return rows


def visits(seed: int, service_date: date, cg_rows: list[dict], cl_rows: list[dict],
           auth_rows: list[dict]) -> list[dict]:
    r = _rng(seed, "visits", service_date.isoformat())
    active = [c for c in cg_rows if c["status"] == "active"]
    auth = {a["client_id"]: a["weekly_hours_authorized"] for a in auth_rows}
    rows = []
    n = 0
    for client in cl_rows:
        # Each client has a regular shift length; visit days are spread so the
        # week roughly matches the authorization. A few extra shifts create
        # over-authorization cases for the weekly hours model to catch.
        cr = _rng(seed, "plan", client["client_id"])
        hours = cr.choice([4, 4, 6, 8, 12])
        start_h = cr.choice(START_HOURS)
        p_visit = min(1.0, auth[client["client_id"]] / (7 * hours))
        n_visits = (1 if r.random() < p_visit else 0) + (1 if r.random() < 0.02 else 0)
        for k in range(n_visits):
            n += 1
            shift_start = (start_h + k * hours) % 20   # extra shift follows the first
            sched_start = datetime.combine(service_date, datetime.min.time()) + timedelta(hours=shift_start)
            sched_end = sched_start + timedelta(hours=hours)
            cg = r.choice(active)
            outcome = r.random()
            clock_in = clock_out = ""
            method = ""
            in_lat = in_lon = ""
            status = "completed"
            if outcome < 0.04:                      # missed visit: nobody showed
                status = "missed"
            elif outcome < 0.07:                    # cancelled by client/family
                status = "cancelled"
            else:
                late = max(0, int(r.gauss(4, 9)))   # minutes late
                actual_in = sched_start + timedelta(minutes=late)
                actual_out = sched_end + timedelta(minutes=int(r.gauss(0, 6)))
                if outcome < 0.17:                  # forgot to clock -> manual entry
                    method = "manual"
                else:
                    method = r.choice(["app_gps", "app_gps", "app_gps", "phone_ivr"])
                    clock_in = actual_in.strftime("%Y-%m-%d %H:%M:%S")
                    if outcome > 0.2:               # a few never clock out
                        clock_out = actual_out.strftime("%Y-%m-%d %H:%M:%S")
                if method == "app_gps":
                    far = r.random() < 0.05         # clocked in away from home
                    off = 0.02 if far else 0.0008
                    in_lat = f"{float(client['home_lat']) + r.uniform(-off, off):.5f}"
                    in_lon = f"{float(client['home_lon']) + r.uniform(-off, off):.5f}"
            rows.append({
                "visit_id": f"V{service_date.strftime('%Y%m%d')}{n:04d}",
                "client_id": client["client_id"],
                "caregiver_id": cg["caregiver_id"],
                "service_date": service_date.isoformat(),
                "scheduled_start": sched_start.strftime("%Y-%m-%d %H:%M:%S"),
                "scheduled_end": sched_end.strftime("%Y-%m-%d %H:%M:%S"),
                "visit_status": status,
                "clock_in": clock_in,
                "clock_out": clock_out,
                "clock_method": method,
                "clock_in_lat": in_lat,
                "clock_in_lon": in_lon,
                "updated_at": f"{service_date.isoformat()} 23:30:00",
            })
    # Real extracts contain duplicates; keep ~1% so silver has to dedupe them.
    dupes = [dict(v) for v in rows if r.random() < 0.01]
    return rows + dupes


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def generate(service_date: date, out_dir: Path, seed: int = 42) -> Path:
    day_dir = out_dir / f"service_date={service_date.isoformat()}"
    cg = caregivers(seed, service_date)
    cl = clients(seed)
    write_csv(day_dir / "caregivers.csv", cg)
    write_csv(day_dir / "clients.csv", cl)
    au = authorizations(seed, cl)
    write_csv(day_dir / "authorizations.csv", au)
    write_csv(day_dir / "visits.csv", visits(seed, service_date, cg, cl, au))
    return day_dir


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--date", required=True, help="service date YYYY-MM-DD")
    p.add_argument("--days", type=int, default=1, help="generate N consecutive days")
    p.add_argument("--out", default="data/landing")
    p.add_argument("--seed", type=int, default=42)
    a = p.parse_args()
    start = date.fromisoformat(a.date)
    for i in range(a.days):
        d = generate(start + timedelta(days=i), Path(a.out), a.seed)
        print(f"wrote {d}")


if __name__ == "__main__":
    main()
