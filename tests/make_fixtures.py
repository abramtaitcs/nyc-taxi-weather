"""Synthetic copies of the three sources: small, deterministic, and wrong on purpose.

The files have the same names, columns and types as the real ones (read from the real Parquet
footers and a real Open-Meteo response), so the whole pipeline can run offline in seconds.

Three things are planted, in exact known amounts:
  1. a weather effect: fewer trips, higher fares and different tips in rain and in snow;
  2. a day-type effect: weekends and holidays are twice as busy in every weather, and most planted
     snow falls on Sundays, so a comparison that pools day types gets the weather effect wrong;
  3. bad records of every kind the silver layer is supposed to handle.

`build()` returns what it planted, so tests/smoke.py can assert the models recover exactly that.
Nothing here is random.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

WINDOW_START = datetime(2025, 12, 1)
WINDOW_END = datetime(2026, 3, 1)  # exclusive
EST_OFFSET_SECONDS = 5 * 3600  # the whole window is in Eastern Standard Time (no clock change)

# --- planted weather -------------------------------------------------------------------------
SNOW_DAYS = {date(2025, 12, 14), date(2026, 1, 25), date(2026, 2, 22), date(2026, 2, 23)}  # all day
RAIN_DAYS = {date(2025, 12, 2), date(2025, 12, 19), date(2026, 1, 10), date(2026, 2, 20)}  # 06:00-18:00
DRIZZLE_DAY = date(2025, 12, 5)  # 0.1 mm an hour: below the rain threshold, must stay "dry"

# --- planted weather effect ------------------------------------------------------------------
TRIPS_PER_HOUR = {
    "Manhattan": {"dry": 10, "rain": 8, "snow": 5},
    "Queens": {"dry": 2, "rain": 2, "snow": 1},
    "Brooklyn": {"dry": 1, "rain": 1, "snow": 0},  # and only between 08:00 and 20:00: many empty hours
}
BROOKLYN_HOURS = range(8, 20)
HOLIDAYS = {date(2025, 12, 25), date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16)}  # the seed's dates in the window
WEEKEND_FACTOR = 2  # weekends and holidays: twice the trips of a weekday, in every weather
FARE = {"dry": 20.00, "rain": 22.00, "snow": 25.00}
TIP_SHARE = {"dry": 0.20, "rain": 0.18, "snow": 0.25}  # of the fare, card payments only

# Column names and types exactly as in the real monthly files (written by Apache Arrow).
TRIP_SCHEMA = pa.schema([
    ("VendorID", pa.int32()),
    ("tpep_pickup_datetime", pa.timestamp("us")),
    ("tpep_dropoff_datetime", pa.timestamp("us")),
    ("passenger_count", pa.int64()),
    ("trip_distance", pa.float64()),
    ("RatecodeID", pa.int64()),
    ("store_and_fwd_flag", pa.large_string()),
    ("PULocationID", pa.int32()),
    ("DOLocationID", pa.int32()),
    ("payment_type", pa.int64()),
    ("fare_amount", pa.float64()),
    ("extra", pa.float64()),
    ("mta_tax", pa.float64()),
    ("tip_amount", pa.float64()),
    ("tolls_amount", pa.float64()),
    ("improvement_surcharge", pa.float64()),
    ("total_amount", pa.float64()),
    ("congestion_surcharge", pa.float64()),
    ("Airport_fee", pa.float64()),
    ("cbd_congestion_fee", pa.float64()),
])
AMOUNT_COLUMNS = [
    "fare_amount", "extra", "mta_tax", "tip_amount", "tolls_amount", "improvement_surcharge",
    "total_amount", "congestion_surcharge", "Airport_fee", "cbd_congestion_fee",
]


def condition(hour: datetime) -> str:
    """The weather during the hour that starts at `hour` (New York wall-clock time)."""
    if hour.date() in SNOW_DAYS:
        return "snow"
    if hour.date() in RAIN_DAYS and 6 <= hour.hour < 18:
        return "rain"
    return "dry"


def is_weekend_or_holiday(hour: datetime) -> bool:
    return hour.weekday() >= 5 or hour.date() in HOLIDAYS


def window_hours() -> list[datetime]:
    count = int((WINDOW_END - WINDOW_START).total_seconds() // 3600)
    return [WINDOW_START + timedelta(hours=i) for i in range(count)]


# --- zones -------------------------------------------------------------------------------------
def zone_rows() -> list[tuple[int, str, str, str]]:
    """265 rows with the real file's quirks: borough counts, two placeholder rows, repeated zone names."""
    rows = [(1, "EWR", "Newark Airport", "EWR")]
    blocks = [("Manhattan", 69), ("Queens", 69), ("Brooklyn", 61), ("Bronx", 43), ("Staten Island", 20)]
    location_id = 2
    for borough, size in blocks:
        for _ in range(size):
            service_zone = "Yellow Zone" if borough == "Manhattan" else "Boro Zone"
            rows.append((location_id, borough, f"{borough} zone {location_id}", service_zone))
            location_id += 1
    for duplicate_ids, name in [((56, 57), "Corona"), ((103, 104, 105), "Governor's Island/Ellis Island/Liberty Island")]:
        for duplicate_id in duplicate_ids:
            row = rows[duplicate_id - 1]
            rows[duplicate_id - 1] = (row[0], row[1], name, row[3])
    rows.append((264, "Unknown", "N/A", "N/A"))
    rows.append((265, "N/A", "Outside of NYC", "N/A"))
    return rows


def write_zones(path: Path, rows: list[tuple[int, str, str, str]]) -> None:
    lines = ['"LocationID","Borough","Zone","service_zone"']
    lines += [f'{location_id},"{borough}","{zone}","{service_zone}"' for location_id, borough, zone, service_zone in rows]
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))  # the real file uses CRLF


# --- weather -----------------------------------------------------------------------------------
def write_weather(path: Path) -> None:
    """An Open-Meteo archive response for the window padded by one day on each side, unixtime format.

    Accumulated variables follow the API's convention: the value stamped at T is what fell in the
    hour BEFORE T. Silver has to shift them back for the planted effect to line up with the trips.
    """
    start = WINDOW_START - timedelta(days=1)
    stamps = [start + timedelta(hours=i) for i in range((92) * 24)]
    hourly: dict[str, list] = {name: [] for name in (
        "time", "temperature_2m", "apparent_temperature", "precipitation", "rain", "snowfall",
        "snow_depth", "weather_code", "wind_speed_10m",
    )}
    for stamp in stamps:
        now, previous = condition(stamp), condition(stamp - timedelta(hours=1))
        rain = 1.5 if previous == "rain" else 0.1 if (stamp - timedelta(hours=1)).date() == DRIZZLE_DAY else 0.0
        snowfall = 1.0 if previous == "snow" else 0.0
        temperature = -4.0 if now == "snow" else round(2 + 5 * math.sin((stamp.hour - 9) / 24 * 2 * math.pi), 1)
        hourly["time"].append(int((stamp - datetime(1970, 1, 1)).total_seconds()) + EST_OFFSET_SECONDS)
        hourly["temperature_2m"].append(temperature)
        hourly["apparent_temperature"].append(round(temperature - 3.0, 1))
        hourly["precipitation"].append(round(rain + snowfall * 10 / 7, 2))
        hourly["rain"].append(rain)
        hourly["snowfall"].append(snowfall)
        hourly["snow_depth"].append(0.1 if now == "snow" else 0.0)
        hourly["weather_code"].append(73 if now == "snow" else 61 if now == "rain" else 3)
        hourly["wind_speed_10m"].append(10.0)
    response = {
        "latitude": 40.738136, "longitude": -74.04254, "generationtime_ms": 0.1,
        "utc_offset_seconds": -18000, "timezone": "America/New_York", "timezone_abbreviation": "GMT-5",
        "elevation": 32.0,
        "hourly_units": {
            "time": "unixtime", "temperature_2m": "°C", "apparent_temperature": "°C", "precipitation": "mm",
            "rain": "mm", "snowfall": "cm", "snow_depth": "m", "weather_code": "wmo code", "wind_speed_10m": "km/h",
        },
        "hourly": hourly,
    }
    path.write_text(json.dumps(response), encoding="utf-8")


# --- trips -------------------------------------------------------------------------------------
def make_trip(pickup: datetime, pickup_zone: int, dropoff_zone: int, weather: str, slot: int) -> dict:
    """One ordinary trip. `slot` cycles the payment type: 3 card, 1 cash, 1 "flex fare" in every 5."""
    payment_type = (1, 1, 1, 2, 0)[slot % 5]
    is_flex = payment_type == 0  # the real feed leaves five fields null on these rows (about 29% of rows)
    fare = FARE[weather] + (10.0 if is_flex else 0.0)  # priced higher, as in the real feed; kept out of the fare metric
    tip = round(fare * TIP_SHARE[weather], 2) if payment_type == 1 else 0.0
    trip = {
        "VendorID": 6 if is_flex else slot % 2 + 1,
        "tpep_pickup_datetime": pickup,
        "tpep_dropoff_datetime": pickup + timedelta(minutes=15),
        "passenger_count": None if is_flex else 1,
        "trip_distance": 4.0,
        "RatecodeID": None if is_flex else 1,
        "store_and_fwd_flag": None if is_flex else "N",
        "PULocationID": pickup_zone,
        "DOLocationID": dropoff_zone,
        "payment_type": payment_type,
        "fare_amount": fare,
        "extra": 1.0,
        "mta_tax": 0.5,
        "tip_amount": tip,
        "tolls_amount": 0.0,
        "improvement_surcharge": 1.0,
        "congestion_surcharge": None if is_flex else 2.5,
        "Airport_fee": None if is_flex else 0.0,
        "cbd_congestion_fee": 0.75,
    }
    trip["total_amount"] = round(fare + tip + 1.0 + 0.5 + 1.0 + (0.0 if is_flex else 2.5) + 0.75, 2)
    return trip


def build(mirror: Path) -> dict:
    """Write the three sources under `mirror`, laid out like the real hosts, and return what was planted."""
    (mirror / "trip-data").mkdir(parents=True, exist_ok=True)
    (mirror / "misc").mkdir(parents=True, exist_ok=True)
    (mirror / "v1").mkdir(parents=True, exist_ok=True)

    zones = zone_rows()
    write_zones(mirror / "misc" / "taxi_zone_lookup.csv", zones)
    write_weather(mirror / "v1" / "archive")  # served at /v1/archive, whatever the query string

    zone_ids = {borough: [row[0] for row in zones if row[1] == borough] for borough in TRIPS_PER_HOUR}

    # Ordinary trips, hour by hour, in the amounts the planted weather effect dictates.
    trips: list[dict] = []
    for hour in window_hours():
        weather = condition(hour)
        for borough, per_hour in TRIPS_PER_HOUR.items():
            if borough == "Brooklyn" and hour.hour not in BROOKLYN_HOURS:
                continue
            trips_this_hour = per_hour[weather] * (WEEKEND_FACTOR if is_weekend_or_holiday(hour) else 1)
            for slot in range(trips_this_hour):
                pickup = hour + timedelta(minutes=slot * 2 + 1, seconds=(slot * 7 + hour.day) % 60)
                pickup_zone = zone_ids[borough][slot % len(zone_ids[borough])]
                dropoff_zone = zone_ids["Manhattan"][(slot + 3) % len(zone_ids["Manhattan"])]
                trips.append(make_trip(pickup, pickup_zone, dropoff_zone, weather, slot) | {"_borough": borough, "_weather": weather})

    # What the gold layer should report, tallied here independently of any SQL.
    summary: dict = {}
    for borough in TRIPS_PER_HOUR:
        for weather in ("dry", "rain", "snow"):
            hours = sum(1 for hour in window_hours() if condition(hour) == weather)
            selected = [t for t in trips if t["_borough"] == borough and t["_weather"] == weather]
            cards = [t for t in selected if t["payment_type"] == 1]
            metered = [t for t in selected if t["payment_type"] != 0]
            summary[f"{borough}|{weather}"] = {
                "n_hours": hours,
                "trip_count": len(selected),
                "avg_fare": FARE[weather] if metered else None,
                "tip_pct": TIP_SHARE[weather] if cards else None,
                # vs dry weather in the same hours: the planted effect is the same in every hour
                "avg_fare_change": FARE[weather] - FARE["dry"] if metered else None,
                "tip_pct_change": TIP_SHARE[weather] - TIP_SHARE["dry"] if cards else None,
            }

    def month_file(pickup: datetime) -> str:
        return f"yellow_tripdata_{pickup:%Y-%m}.parquet"

    files: dict[str, list[dict]] = {f"yellow_tripdata_{m}.parquet": [] for m in ("2025-12", "2026-01", "2026-02")}
    for trip in trips:
        files[month_file(trip["tpep_pickup_datetime"])].append(trip)
    december, january, february = files.values()

    # Like the real files, a monthly file can hold trips picked up just before the month started.
    new_years_eve = [t for t in december if t["tpep_pickup_datetime"] >= datetime(2025, 12, 31, 23)]
    for trip in new_years_eve[:3]:
        december.remove(trip)
        january.append(trip)

    # --- records that must be kept, but are odd (changed in place, so trip counts do not move) ---
    quiet_day = [t for t in january if t["tpep_pickup_datetime"].date() == date(2026, 1, 5) and t["_borough"] == "Manhattan"]
    cards = [t for t in quiet_day if t["payment_type"] == 1]
    others = [t for t in quiet_day if t["payment_type"] != 1]
    for trip in cards[0:12]:
        trip["trip_distance"] = 0.0
    for trip in cards[12:15]:
        trip["trip_distance"] = 300000.0
    for trip in cards[15:20]:
        trip["passenger_count"] = 0
    for trip in cards[20:26]:  # like the real feed: no tip, a different price, so out of the fare and tip metrics
        trip["RatecodeID"] = 99
        trip["fare_amount"] = 33.5
        trip["tip_amount"] = 0.0
    for trip in cards[26:28]:
        trip["tip_amount"] = -1.0  # a negative tip on a normal fare: out of the tip metric only
    for trip in cards[28:30]:
        trip["tip_amount"] = 50.0  # a tip above the fare cap: out of the tip metric only
    # Wrong dropoff times: the trip is kept (it still counts), only its duration is blanked.
    for trip in cards[30:33]:
        trip["tpep_dropoff_datetime"] = trip["tpep_pickup_datetime"]  # how vendor 7 stamps every trip
    for trip in cards[33:36]:
        trip["tpep_dropoff_datetime"] = trip["tpep_pickup_datetime"] - timedelta(minutes=5)
    for trip in cards[36:38]:
        trip["tpep_dropoff_datetime"] = trip["tpep_pickup_datetime"] + timedelta(hours=23, minutes=10)
    for trip in others[0:4]:
        trip["fare_amount"] = 0.0  # out of the fare metric only
    for trip in others[4:6]:
        trip["fare_amount"] = 2500.0  # above the fare cap: out of the fare metric only
    kept_oddities = {
        "zero_distance": 12, "distance_over_100_miles": 3, "zero_passengers": 5, "rate_code_unknown_99": 6,
        "negative_tip": 2, "fare_zero": 4, "fare_over_cap": 2, "tip_over_cap": 2,
        "zero_duration": 3, "dropoff_before_pickup": 3, "duration_over_limit": 2,
    }

    # Trips picked up in the two placeholder zones: valid, counted under the "Unknown" borough.
    unknown_zone = [
        make_trip(datetime(2026, 1, 6, 9, 10 + i), 264 if i < 5 else 265, zone_ids["Manhattan"][0], "dry", 0)
        for i in range(9)
    ]
    january += unknown_zone
    kept_oddities["pickup_zone_unknown"] = 9

    # --- records that must be rejected (added, so they never touch the planted trip counts) ------
    rejected = Counter()

    for trip in january[100:107]:  # 7 exact copies inside one file
        january.append(dict(trip))
    for trip in december[-3:]:  # 3 trips delivered again in the next month's file
        january.append(dict(trip))
    rejected["duplicate"] = 10

    template = lambda pickup: make_trip(pickup, zone_ids["Manhattan"][1], zone_ids["Manhattan"][2], "dry", 0)

    december += [template(datetime(2025, 11, 30, 20, 40 + i)) for i in range(4)]  # before the window
    february += [template(datetime(2026, 3, 1, 0, 10 + i)) for i in range(5)]  # after the window
    rejected["pickup_outside_window"] = 9

    reversed_trips = [t for t in december if t["payment_type"] == 1][500:508]
    for trip in reversed_trips:  # a reversal row: the same trip again with every amount negated
        reversal = dict(trip) | {"payment_type": 4}
        for column in AMOUNT_COLUMNS:
            reversal[column] = -trip[column]
        december.append(reversal)
    rejected["negative_amount"] = 8

    # --- write the Parquet files with the real column names and types --------------------------
    bronze_rows = 0
    for name, rows in files.items():
        table = pa.Table.from_pylist([{column: row[column] for column in TRIP_SCHEMA.names} for row in rows], schema=TRIP_SCHEMA)
        if name.endswith("2026-02.parquet"):
            # Planted schema drift: one file spells a column differently, as older real files did.
            table = table.rename_columns([column.replace("Airport_fee", "airport_fee") for column in table.column_names])
        pq.write_table(table, mirror / "trip-data" / name)
        bronze_rows += len(rows)

    return {
        "bronze_rows": bronze_rows,
        "rejected": dict(rejected),
        "valid_trips": bronze_rows - sum(rejected.values()),
        "kept_oddities": kept_oddities,
        "reversals_with_a_kept_twin": 8,
        "window_hours": len(window_hours()),
        "summary": summary,
    }


if __name__ == "__main__":
    print(json.dumps(build(Path(".smoke/mirror")), indent=1))
