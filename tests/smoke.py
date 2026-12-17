"""Offline end-to-end check.

Serves synthetic sources from a local folder, runs the real loader, `dbt build` and the publish
step against them, then asserts the pipeline recovered exactly what tests/make_fixtures.py planted:
every bad record rejected for the right reason, every odd record kept, and the planted weather
effect reported to the decimal. No internet needed; runs in well under a minute.

    uv run python run.py smoke
"""

from __future__ import annotations

import functools
import http.server
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import make_fixtures  # noqa: E402
from el.load import sql_path  # noqa: E402
from run import DBT_ARGS, tool  # noqa: E402

WORK = ROOT / ".smoke"
EXPECTED_DEMAND_CHANGE = {  # vs dry weather in the same hours of day
    "Manhattan|rain": -0.20, "Manhattan|snow": -0.50,
    "Queens|rain": 0.0, "Queens|snow": -0.50,
    "Brooklyn|rain": 0.0, "Brooklyn|snow": -1.0,
}


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:  # keep the test output readable
        pass


def run_pipeline() -> dict:
    shutil.rmtree(WORK, ignore_errors=True)
    planted = make_fixtures.build(WORK / "mirror")

    # A local web server stands in for the TLC host and the weather API.
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietHandler, directory=str(WORK / "mirror")))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base_url = f"http://127.0.0.1:{server.server_address[1]}"

    env = os.environ | {
        "TLC_BASE_URL": base_url,
        "WEATHER_API_URL": f"{base_url}/v1/archive",
        "LANDING_DIR": str(WORK / "landing"),
        "WAREHOUSE_PATH": str(WORK / "warehouse.duckdb"),
        "EXTRACT_DIR": str(WORK / "extract"),
        "NO_PROXY": "127.0.0.1,localhost",
    }

    def step(*command: str) -> None:
        print("\n$ " + " ".join(command), flush=True)
        subprocess.run(command, cwd=ROOT, env=env, check=True)

    load = (sys.executable, "-m", "el.load", "--start", "2025-12", "--months", "3")
    step(*load)
    step(*load)  # a second run must change nothing: no re-download, same bronze
    step(tool("dbt"), "build", *DBT_ARGS)
    step(sys.executable, "-m", "el.publish")
    server.shutdown()
    return planted


def check(planted: dict) -> list[str]:
    failures: list[str] = []
    con = duckdb.connect(str(WORK / "warehouse.duckdb"), read_only=True)

    def value(sql: str):
        return con.execute(sql).fetchone()[0]

    def expect(label: str, actual, wanted) -> None:
        if isinstance(wanted, float):
            ok = actual is not None and abs(float(actual) - wanted) < 1e-9
        else:
            ok = actual == wanted
        print(f"  {'ok  ' if ok else 'FAIL'}  {label}: {actual}" + ("" if ok else f"   (expected {wanted})"))
        if not ok:
            failures.append(label)

    print("\nBronze, silver and gold row counts")
    expect("bronze trip rows", value("select count(*) from bronze.yellow_trips"), planted["bronze_rows"])
    expect("files in the manifest after two runs", value("select count(*) from bronze.load_manifest"), 5)
    expect("valid trips in silver", value("select count(*) from silver.stg_yellow_trips"), planted["valid_trips"])
    expect("valid trips in the fact", value("select count(*) from gold.fct_trips"), planted["valid_trips"])
    expect("hours in the hour dimension", value("select count(*) from gold.dim_weather_hour"), planted["window_hours"])
    expect("mart rows (every hour x 7 boroughs)", value("select count(*) from gold.mart_borough_hour"), planted["window_hours"] * 7)
    expect("trips in the Unknown borough", value("select sum(trip_count) from gold.mart_borough_hour where pickup_borough = 'Unknown'"), planted["kept_oddities"]["pickup_zone_unknown"])

    print("\nBad records: rejected for the right reason")
    rejected = dict(con.execute("select reject_reason, count(*) from silver.trips_rejected group by 1").fetchall())
    for reason, wanted in planted["rejected"].items():
        expect(reason, rejected.pop(reason, 0), wanted)
    expect("no other reject reasons", rejected, {})

    print("\nOdd records: kept, and counted in the profile")
    profile = dict(con.execute("select finding, trip_rows from silver.dq_trips_profile").fetchall())
    for finding, wanted in planted["kept_oddities"].items():
        expect(finding, profile.get(finding), wanted)
    expect("negative rows that mirror a kept trip", profile.get("negative_amount_rows_with_a_kept_twin"), planted["reversals_with_a_kept_twin"])

    print("\nPlanted weather effect, read from the published extract (what the page shows)")
    extract = sql_path(WORK / "extract" / "rpt_weather_impact_summary.parquet")
    rows = con.execute(f"""
        select pickup_borough || '|' || weather_condition, n_hours, trip_count, avg_fare, tip_pct, demand_change_vs_dry,
               avg_fare_change_vs_dry, tip_pct_change_vs_dry
        from '{extract}' where day_type = 'all' and time_of_day = 'all'
    """).fetchall()
    reported = {key: rest for key, *rest in rows}
    for key, wanted in planted["summary"].items():
        n_hours, trip_count, avg_fare, tip_pct, demand_change, fare_change, tip_change = reported[key]
        expect(f"{key} hours", n_hours, wanted["n_hours"])
        expect(f"{key} trips", trip_count, wanted["trip_count"])
        if wanted["avg_fare"] is not None:
            expect(f"{key} average fare", avg_fare, wanted["avg_fare"])
        if wanted["tip_pct"] is not None:
            expect(f"{key} tip share", tip_pct, wanted["tip_pct"])
        if wanted["avg_fare_change"] is not None:
            expect(f"{key} average fare change vs dry", fare_change, wanted["avg_fare_change"])
        if wanted["tip_pct_change"] is not None:
            expect(f"{key} tip share change vs dry", tip_change, wanted["tip_pct_change"])
        if key in EXPECTED_DEMAND_CHANGE:
            expect(f"{key} demand change vs dry", demand_change, EXPECTED_DEMAND_CHANGE[key])

    print("\nDay counts and thin-sample flags (they decide what the page hides)")
    rows = con.execute(f"""
        select pickup_borough || '|' || weather_condition, n_days, is_thin_demand
        from '{extract}' where day_type = 'all' and time_of_day = 'all'
    """).fetchall()
    flags = {key: (n_days, thin) for key, n_days, thin in rows}
    expect("days with rain", flags["Manhattan|rain"][0], len(make_fixtures.RAIN_DAYS))
    expect("days with snow", flags["Manhattan|snow"][0], len(make_fixtures.SNOW_DAYS))
    expect("Manhattan snow is not thin (4 days, 840 trips)", flags["Manhattan|snow"][1], False)
    expect("Brooklyn snow is thin (no trips)", flags["Brooklyn|snow"][1], True)

    print("\nThe same effect within each day type (weekends and holidays are twice as busy in every weather)")
    rows = con.execute(f"""
        select pickup_borough || '|' || weather_condition, day_type, demand_change_vs_dry
        from '{extract}' where day_type <> 'all' and time_of_day = 'all' order by 1, 2
    """).fetchall()
    for key, day_type, demand_change in rows:
        if key in EXPECTED_DEMAND_CHANGE:
            expect(f"{key} {day_type} demand change vs dry", demand_change, EXPECTED_DEMAND_CHANGE[key])

    print("\nThe same effect within each four-hour block of the day, all days (what the heatmap shows)")
    rows = con.execute(f"""
        select pickup_borough || '|' || weather_condition, time_of_day, demand_change_vs_dry
        from '{extract}' where day_type = 'all' and time_of_day <> 'all' and demand_change_vs_dry is not null order by 1, 2
    """).fetchall()
    for key, time_of_day, demand_change in rows:
        if key in EXPECTED_DEMAND_CHANGE:
            expect(f"{key} {time_of_day} demand change vs dry", demand_change, EXPECTED_DEMAND_CHANGE[key])
    return failures


if __name__ == "__main__":
    failures = check(run_pipeline())
    if failures:
        print(f"\nSMOKE TEST FAILED: {len(failures)} check(s) did not match what was planted.")
        sys.exit(1)
    print("\nSMOKE TEST PASSED: the pipeline recovered exactly what was planted.")
