"""The analytics page: how does weather affect taxi demand, average fare and tip percentage,
by pickup borough and hour of day?

It reads only the small Parquet extract in app/data/ (written by el/publish.py). Every number
is computed in dbt; this page filters and draws.

    uv run python run.py dashboard
"""

from __future__ import annotations

import os
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

DATA = Path(os.environ.get("EXTRACT_DIR", Path(__file__).parent / "data"))
# One fixed colour per condition, so a filter never repaints a line.
CONDITIONS = {"dry": "#257de0", "rain": "#f47230", "snow": "#00b894"}
DAY_TYPES = {"weekday": "Weekdays", "weekend_or_holiday": "Weekends and holidays"}
METRICS = [  # column, chart title, axis format, column with the change vs dry, y axis starts at zero
    ("trips_per_hour", "Demand: trips per hour", ",.0f", "demand_change_vs_dry", True),
    ("avg_fare", "Average metered fare (flex fares excluded)", "$.2f", "avg_fare_change_vs_dry", False),
    ("tip_pct", "Tip percentage (card trips with a recorded tip)", ".0%", "tip_pct_change_vs_dry", False),
]

st.set_page_config(page_title="NYC taxis and weather", layout="wide")
st.title("How does weather affect NYC yellow taxi demand, fares and tips?")

if not (DATA / "rpt_weather_impact.parquet").exists():
    st.error("No data yet. Build it with `uv run python run.py all`, then reload this page.")
    st.stop()


@st.cache_data
def load(name: str) -> pd.DataFrame:
    return pd.read_parquet(DATA / f"{name}.parquet")


cells, summary, run = load("rpt_weather_impact"), load("rpt_weather_impact_summary"), load("run_summary").iloc[0]
last_day = run.window_end - pd.Timedelta(days=1)
st.caption(
    f"Yellow taxi pickups {run.window_start:%d %b %Y} to {last_day:%d %b %Y}: {run.valid_trips:,} valid trips "
    f"({run.rejected_records:,} bad records rejected). Weather is one modelled point for the whole city. "
    "Fewer trips in bad weather is realised demand: drivers stay home too."
)

boroughs = sorted(cells.pickup_borough.unique())
borough = st.sidebar.selectbox("Pickup borough", boroughs, index=boroughs.index("Manhattan") if "Manhattan" in boroughs else 0)
day_type = st.sidebar.radio("Day type", list(DAY_TYPES), format_func=DAY_TYPES.get)
hide_thin = st.sidebar.toggle(
    "Hide low-sample points", value=True, help="Points built on fewer than 3 observed hours, and tip points built on fewer than 500 card trips."
)

# Headline: each condition against dry weather in the SAME hours of day on the SAME day type.
st.subheader(f"{borough}, {DAY_TYPES[day_type].lower()}: change vs dry weather in the same hours")
in_borough = summary[summary.pickup_borough == borough]
picked = in_borough[in_borough.day_type == day_type].set_index("weather_condition")
pooled = in_borough[in_borough.day_type == "all"].set_index("weather_condition")
borough_trips = picked.trip_count.sum()
if borough_trips < 10_000:
    st.warning(f"Only {borough_trips:,} yellow taxi pickups in this selection over three months: treat these numbers as noise.")


def tile(column, label: str, value, change, value_format: str, change_format: str) -> None:
    # Neutral delta colour on purpose: fewer trips or a higher fare is not "good" or "bad".
    if pd.isna(value) or pd.isna(change):
        column.metric(label, "n/a")
    else:
        column.metric(label, value_format.format(value), change_format.format(change), delta_color="off")


for condition in ("rain", "snow"):
    if condition not in picked.index:
        st.write(f"No {condition} hours in this selection.")
        continue
    row, name = picked.loc[condition], condition.title()
    tip_pct = None if row.is_tip_low_sample else row.tip_pct  # too few card trips: shown as n/a
    demand, fare, tip = st.columns(3)
    tile(demand, f"{name}: trips per hour", row.trips_per_hour, row.demand_change_vs_dry, "{:,.1f}", "{:+.1%} vs dry")
    tile(fare, f"{name}: average fare", row.avg_fare, row.avg_fare_change_vs_dry, "${:.2f}", "{:+.2f} $ vs dry")
    tile(tip, f"{name}: tip percentage", tip_pct, 100 * row.tip_pct_change_vs_dry, "{:.1%}", "{:+.1f} pts vs dry")
    st.caption(
        f"Based on {row.n_hours:,} {condition} hours on {row.n_days} days: {row.trip_count:,} trips, "
        f"{row.tip_trip_count:,} of them card trips with a recorded tip."
    )

if {"rain", "snow"} <= set(pooled.index):
    st.caption(
        f"All days combined (each day type against its own dry baseline): trips per hour "
        f"{pooled.loc['rain'].demand_change_vs_dry:+.1%} in rain and {pooled.loc['snow'].demand_change_vs_dry:+.1%} in snow."
    )

# Charts: one per metric, x = hour of day, one line per weather condition.
view = cells[(cells.pickup_borough == borough) & (cells.day_type == day_type)].sort_values("hour_of_day")
for column, title, fmt, change, from_zero in METRICS:
    data = view.copy()
    data["is_thin"] = data.is_low_sample | (data.is_tip_low_sample if column == "tip_pct" else False)
    if column == "tip_pct":
        data[change] = 100 * data[change]  # percentage points
    if hide_thin:  # blank the value rather than drop the row, so the line breaks instead of bridging the gap
        data.loc[data.is_thin, column] = None
    base = alt.Chart(data, title=title).encode(
        x=alt.X("hour_of_day:Q", title="Hour of day (pickup)", scale=alt.Scale(domain=[0, 23]), axis=alt.Axis(tickCount=24)),
        y=alt.Y(f"{column}:Q", title=None, axis=alt.Axis(format=fmt), scale=alt.Scale(zero=from_zero)),
        color=alt.Color("weather_condition:N", title=None, scale=alt.Scale(domain=list(CONDITIONS), range=list(CONDITIONS.values())),
                        legend=alt.Legend(orient="top")),
        tooltip=[
            alt.Tooltip("hour_of_day:Q", title="Hour"),
            alt.Tooltip("weather_condition:N", title="Weather"),
            alt.Tooltip(f"{column}:Q", title=title, format=fmt),
            alt.Tooltip(f"{change}:Q", title="Change vs dry", format={"avg_fare": "+$.2f", "tip_pct": "+.1f"}.get(column, "+.1%")),
            alt.Tooltip("n_hours:Q", title="Observed hours"),
            alt.Tooltip("trip_count:Q", title="Trips", format=","),
        ],
    )
    points = base.mark_point(filled=True, size=64).encode(opacity=alt.condition("datum.is_thin", alt.value(0.35), alt.value(1.0)))
    line = base.mark_line(strokeWidth=2, invalid="break-paths-filter-domains")
    st.altair_chart((line + points).properties(height=320), width="stretch")

st.markdown(
    """
**How to read this.** Each condition is compared with dry weather in the same borough, day type
and hour of day, so a Sunday storm at 3 a.m. is not compared with a dry weekday rush hour. Snow wins
over rain when both fell. Demand counts every valid trip. Average fare is the metered fare, so it
leaves out flex-fare trips, which are priced differently; their share rises in snow, which is a
weather effect of its own. Tip percentage is card tips over card fares, leaving out rate code 99
trips (which never record a tip) and tips larger than the fare; cash tips are never recorded. Weather
is one modelled grid point and the window is three winter months: rain and snow each come from fewer
than 20 days. Faded points rest on fewer than 3 observed hours, or tips on fewer than 500 card trips.
"""
)
with st.expander("Table view of the chart data"):
    st.dataframe(view.drop(columns=["pickup_borough", "day_type"]), hide_index=True)
