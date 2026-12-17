"""Publish.

Copies the small gold report views to Parquet files so the Streamlit page, local or hosted,
reads a few kilobytes of finished numbers and never needs the warehouse.

    python -m el.publish
"""

from __future__ import annotations

import os
from pathlib import Path

import duckdb

from el.load import sql_path

WAREHOUSE = Path(os.environ.get("WAREHOUSE_PATH", "data/warehouse.duckdb"))
EXTRACT_DIR = Path(os.environ.get("EXTRACT_DIR", "app/data"))

EXTRACTS = {
    "rpt_weather_impact": "select * from gold.rpt_weather_impact",
    "rpt_weather_impact_summary": "select * from gold.rpt_weather_impact_summary",
    # One row of context for the page header: what was loaded and how much was rejected.
    "run_summary": """
        select
            window_start,
            window_end,
            (select count(*) from gold.fct_trips) as valid_trips,
            (select count(*) from silver.trips_rejected) as rejected_records,
            (select max(_loaded_at) from bronze.yellow_trips) as loaded_at
        from silver.int_load_window
    """,
}


def main() -> None:
    EXTRACT_DIR.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(WAREHOUSE), read_only=True) as con:
        for name, query in EXTRACTS.items():
            target = EXTRACT_DIR / f"{name}.parquet"
            con.execute(f"copy ({query}) to '{sql_path(target)}' (format parquet)")
            rows = con.execute(f"select count(*) from '{sql_path(target)}'").fetchone()[0]
            print(f"  published        {target.as_posix()}  ({rows:,} rows)")


if __name__ == "__main__":
    main()
