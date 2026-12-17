"""Extract and load.

Pulls the three public sources into a landing folder, then loads them as-is into DuckDB
bronze tables. Nothing is cleaned here: typing, deduplication and bad-record handling are dbt's job.

    python -m el.load --start 2025-12 --months 3
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import requests

# Sources. The environment overrides exist so the offline smoke test can point at a local mirror.
TLC_BASE_URL = os.environ.get("TLC_BASE_URL", "https://d37ci6vzurychx.cloudfront.net")
WEATHER_API_URL = os.environ.get("WEATHER_API_URL", "https://archive-api.open-meteo.com/v1/archive")

NYC_LATITUDE, NYC_LONGITUDE = 40.7128, -74.0060
WEATHER_VARIABLES = (
    "temperature_2m,apparent_temperature,precipitation,rain,snowfall,snow_depth,weather_code,wind_speed_10m"
)

USER_AGENT = "nyc-taxi-weather-exercise/0.1 (python-requests)"
RETRYABLE_STATUS = {403, 408, 429, 500, 502, 503, 504}


def month_starts(start: str, months: int) -> list[date]:
    """'2025-12', 3 -> [2025-12-01, 2026-01-01, 2026-02-01]"""
    year, month = (int(part) for part in start.split("-"))
    return [date(year + (month - 1 + i) // 12, (month - 1 + i) % 12 + 1, 1) for i in range(months)]


def trip_file_name(month: date) -> str:
    return f"yellow_tripdata_{month:%Y-%m}.parquet"


def weather_file_name(months: list[date]) -> str:
    window_end = month_starts(f"{months[-1]:%Y-%m}", 2)[1]
    return f"open_meteo_{months[0]:%Y-%m-%d}_{window_end:%Y-%m-%d}.json"


def record(landing: Path, entry: dict | None) -> None:
    """Append one fetched file to the manifest as soon as it lands, so a later failure cannot lose it."""
    if entry is not None:
        with open(landing / "_manifest.jsonl", "a", encoding="utf-8") as manifest:
            manifest.write(json.dumps(entry) + "\n")


def download(url: str, dest: Path, *, params: dict | None = None, force: bool = False, attempts: int = 4) -> dict | None:
    """Fetch `url` into `dest` and return a manifest entry (None if the file was already landed).

    - Idempotent: a file that is already in the landing folder is not fetched again unless --force.
    - Atomic: bytes go to a .part file that is renamed at the end, so a crash never leaves a
      half-written file under the final name.
    - Retries with exponential backoff on network errors and on throttling / server errors.
    """
    if dest.exists() and not force:
        print(f"  already landed   {dest.name}")
        return None

    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")

    for attempt in range(1, attempts + 1):
        try:
            with requests.get(
                url, params=params, headers={"User-Agent": USER_AGENT}, stream=True, timeout=60
            ) as response:
                if not response.ok:
                    response.content  # read the (small) error body now, so the error below can quote it
                response.raise_for_status()
                digest = hashlib.sha256()
                size = 0
                with open(part, "wb") as handle:
                    for chunk in response.iter_content(chunk_size=1 << 20):
                        handle.write(chunk)
                        digest.update(chunk)
                        size += len(chunk)
                part.replace(dest)
                print(f"  downloaded       {dest.name}  ({size / 1e6:.1f} MB)")
                return {
                    "file": dest.name,
                    "url": response.url,
                    "bytes": size,
                    "sha256": digest.hexdigest(),
                    "source_last_modified": response.headers.get("Last-Modified"),
                    "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                }
        except requests.RequestException as error:
            status = getattr(error.response, "status_code", None)
            if attempt == attempts or (status is not None and status not in RETRYABLE_STATUS):
                # Say why the server refused: for example Open-Meteo's free tier answers 429 with
                # "Daily API request limit exceeded" once one IP address has used its daily quota.
                reason = error.response.text[:300] if error.response is not None else ""
                raise SystemExit(f"Download failed: {url}\n  {error}\n  {reason}".rstrip()) from error
            wait_seconds = 2**attempt
            print(f"  attempt {attempt} failed ({error}); retrying in {wait_seconds}s")
            time.sleep(wait_seconds)
    return None


def extract(landing: Path, months: list[date], force: bool) -> None:
    """Land one Parquet file per month, the zone lookup CSV, and one weather JSON response.

    Each file is added to the append-only manifest (_manifest.jsonl: source URL, size, checksum,
    Last-Modified) the moment it lands.
    """
    for month in months:
        name = trip_file_name(month)
        record(landing, download(f"{TLC_BASE_URL}/trip-data/{name}", landing / "trips" / name, force=force))

    zones = landing / "zones" / "taxi_zone_lookup.csv"
    record(landing, download(f"{TLC_BASE_URL}/misc/taxi_zone_lookup.csv", zones, force=force))

    # Weather is requested one day wider than the trip window on each side. Open-Meteo aligns a
    # response to whole days in ONE fixed UTC offset (the offset on the day you ask, not on the day
    # of the data), so the padding guarantees every New York hour of the window is covered.
    # timeformat=unixtime returns true instants; silver converts them to New York wall-clock time.
    window_start = months[0]
    window_end = month_starts(f"{months[-1]:%Y-%m}", 2)[1]  # first day after the window
    weather_params = {
        "latitude": NYC_LATITUDE,
        "longitude": NYC_LONGITUDE,
        "start_date": (window_start - timedelta(days=1)).isoformat(),
        "end_date": window_end.isoformat(),
        "hourly": WEATHER_VARIABLES,
        "timezone": "America/New_York",
        "timeformat": "unixtime",
    }
    weather = landing / "weather" / weather_file_name(months)
    record(landing, download(WEATHER_API_URL, weather, params=weather_params, force=force))


def sql_path(path: Path) -> str:
    """A path safe to place inside a single-quoted SQL string, with forward slashes on every OS."""
    return path.as_posix().replace("'", "''")


def load_bronze(warehouse: Path, landing: Path, months: list[date]) -> None:
    """Rebuild the bronze tables from the landed files for the requested months only.

    Files for other months may sit in the landing folder from earlier runs; they are not loaded, so
    --start and --months alone set the window. A full rebuild is cheap at this size and makes the
    step idempotent. Each table keeps the source's own column names and types, plus the file it
    came from and when it was loaded.
    """
    trip_files = ", ".join(f"'{sql_path(landing / 'trips' / trip_file_name(month))}'" for month in months)
    warehouse.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(warehouse)) as con:
        con.execute("create schema if not exists bronze")

        # union_by_name tolerates schema drift between monthly files (a column added, or renamed in case only).
        con.execute(f"""
            create or replace table bronze.yellow_trips as
            select * exclude (filename), parse_filename(filename) as _source_file, current_timestamp as _loaded_at
            from read_parquet([{trip_files}], union_by_name = true, filename = true)
        """)

        # all_varchar keeps the lookup exactly as published, including its literal 'N/A' strings.
        con.execute(f"""
            create or replace table bronze.taxi_zones as
            select * exclude (filename), parse_filename(filename) as _source_file, current_timestamp as _loaded_at
            from read_csv('{sql_path(landing / "zones" / "taxi_zone_lookup.csv")}', header = true, all_varchar = true, filename = true)
        """)

        # One row: the API response for this window, with the JSON body untouched.
        con.execute(f"""
            create or replace table bronze.weather_hourly_raw as
            select content as payload, parse_filename(filename) as _source_file, current_timestamp as _loaded_at
            from read_text('{sql_path(landing / "weather" / weather_file_name(months))}')
        """)

        # What was fetched, from where, with size and checksum (empty only if files were landed by hand).
        tables = ["yellow_trips", "taxi_zones", "weather_hourly_raw"]
        manifest = landing / "_manifest.jsonl"
        if manifest.exists() and manifest.stat().st_size > 0:
            con.execute(f"""
                create or replace table bronze.load_manifest as
                select * from read_json_auto('{sql_path(manifest)}')
            """)
            tables.append("load_manifest")

        for table in tables:
            rows = con.execute(f"select count(*) from bronze.{table}").fetchone()[0]
            print(f"  bronze.{table:<20} {rows:>12,} rows")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", default="2025-12", help="first month to load, YYYY-MM (default: 2025-12)")
    parser.add_argument("--months", type=int, default=3, help="number of consecutive months (default: 3)")
    parser.add_argument("--force", action="store_true", help="re-download files that are already landed")
    parser.add_argument("--landing", type=Path, default=Path(os.environ.get("LANDING_DIR", "data/landing")))
    parser.add_argument("--warehouse", type=Path, default=Path(os.environ.get("WAREHOUSE_PATH", "data/warehouse.duckdb")))
    args = parser.parse_args(argv)

    months = month_starts(args.start, args.months)
    print(f"Extract: {months[0]:%Y-%m} to {months[-1]:%Y-%m} -> {args.landing}")
    extract(args.landing, months, args.force)
    print(f"Load: {args.landing} -> {args.warehouse}")
    load_bronze(args.warehouse, args.landing, months)


if __name__ == "__main__":
    main()
