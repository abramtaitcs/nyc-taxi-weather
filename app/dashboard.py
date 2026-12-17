"""The analytics page: how does weather affect taxi demand, average fare and tip percentage,
by pickup borough and hour of day?

It reads only the small Parquet extract in app/data/ (written by el/publish.py). Every number, every
thin-sample flag and every threshold comes from dbt; this page filters and draws.

    uv run python run.py dashboard
"""

from __future__ import annotations

import os
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

DATA = Path(os.environ.get("EXTRACT_DIR", Path(__file__).parent / "data"))

# Colours, checked with a palette validator (all pairs, white surface, colour-blind simulation).
WEATHER = {"dry": "#f47230", "rain": "#4a9bf0", "snow": "#6d28d9"}  # orange, blue, purple
UP, DOWN, MIDDLE, THIN = "#117a58", "#f4736f", "#f1f1f1", "#dcdcdc"  # vs dry: higher, lower, no change, too thin
INK, MUTED, GRID = "#1f2933", "#5f6b76", "#e9e9e9"

DAY_TYPES = {"all": "All days", "weekday": "Weekdays", "weekend_or_holiday": "Weekends & holidays"}
MAIN_BOROUGHS = ["Manhattan", "Queens", "Brooklyn", "Bronx"]  # 99.8% of pickups; the others can be added
TIME_OF_DAY = {"00-04": "Night 0–4", "04-08": "Early 4–8", "08-12": "Morning 8–12",
               "12-16": "Afternoon 12–16", "16-20": "Evening 16–20", "20-24": "Late 20–24"}
# Per measure: its columns in the extract, how a change is scaled and written, and the heatmap's colour limit.
MEASURES = {
    "Trips per hour": dict(value="trips_per_hour", change="demand_change_vs_dry", thin="is_thin_demand", scale=1, counts="trips",
                           axis_fmt=",.0f", change_fmt="+.0%", limit=0.30,
                           text=lambda v: f"{v:,.0f}", label=lambda v: f"{v:+.1%}"),
    "Metered fare": dict(value="avg_fare", change="avg_fare_change_vs_dry", thin="is_thin_fare", scale=1, counts="metered trips",
                         axis_fmt="$.2f", change_fmt="+$.2f", limit=2.0,
                         text=lambda v: f"${v:.2f}", label=lambda v: f"{'+' if v >= 0 else '-'}${abs(v):.2f}"),
    "Tip %": dict(value="tip_pct", change="tip_pct_change_vs_dry", thin="is_thin_tip", scale=100, counts="metered card trips",
                  axis_fmt=".1%", change_fmt="+.1f", limit=2.0,
                  text=lambda v: f"{v:.1%}", label=lambda v: f"{v:+.2f} pts"),
}
# Signs are ASCII "+" and "-" on purpose: Streamlit colours a headline delta by its leading "-".

st.set_page_config(page_title="NYC taxis and weather", page_icon=":material/local_taxi:", layout="wide")


@st.cache_data
def load(name: str) -> pd.DataFrame:
    return pd.read_parquet(DATA / f"{name}.parquet")


def draw(chart: alt.TopLevelMixin) -> None:
    """One quiet look for every chart: recessive axes and grid, text in ink rather than series colours."""
    chart = (chart.configure(font="Source Sans Pro, sans-serif").configure_view(stroke=None)
             .configure_axis(labelColor=MUTED, titleColor=MUTED, labelFontSize=12, titleFontSize=12, titleFontWeight="normal",
                             gridColor=GRID, domainColor=GRID, tickColor=GRID)
             .configure_legend(labelColor=INK, labelFontSize=12))
    st.altair_chart(chart, theme=None, width="stretch")


st.title("How does weather change NYC taxi demand, fares and tips?")
if not (DATA / "rpt_weather_impact.parquet").exists():
    st.error("No data yet. Build it with `uv run python run.py all`, then reload this page.")
    st.stop()

cells, summary, run = load("rpt_weather_impact"), load("rpt_weather_impact_summary"), load("run_summary").iloc[0]
whole_day = summary[summary.time_of_day == "all"]   # borough bars and headline cards
blocks = summary[summary.time_of_day != "all"]       # the time-of-day heatmap
st.caption(
    f"Yellow taxi pickups, {run.window_start:%d %b %Y} to {run.window_end - pd.Timedelta(days=1):%d %b %Y}: "
    f"{run.valid_trips:,} trips ({run.rejected_records:,} bad records rejected). Every number compares rain or snow with "
    "**dry weather in the same hour of day, on the same kind of day**, so a Sunday storm at 3 a.m. is not compared "
    "with a weekday rush hour."
)

# ---- Filter bar --------------------------------------------------------------------------------
by_volume = whole_day[whole_day.day_type == "all"].groupby("pickup_borough").trip_count.sum().sort_values(ascending=False)
with st.container(border=True):
    weather_col, measure_col, days_col = st.columns([1.1, 1.8, 2.2])
    condition = weather_col.segmented_control("Compare with dry", ["rain", "snow"], default="rain", format_func=str.title) or "rain"
    measure = measure_col.segmented_control("Measure", list(MEASURES), default="Trips per hour") or "Trips per hour"
    day_type = days_col.segmented_control("Days", list(DAY_TYPES), default="all", format_func=DAY_TYPES.get) or "all"
    boroughs_col, thin_col = st.columns([5, 1.3], vertical_alignment="bottom")
    boroughs = boroughs_col.multiselect("Pickup boroughs", list(by_volume.index), default=MAIN_BOROUGHS) or MAIN_BOROUGHS
    hide_thin = thin_col.toggle("Hide thin samples", value=True,
                                help=f"Hide numbers that rest on fewer than {run.min_days} days with the weather "
                                     f"or fewer than {run.min_trips} trips.")
spec = MEASURES[measure]
order = [b for b in by_volume.index if b in boroughs]


def prepare(frame: pd.DataFrame, conditions: tuple[str, ...]) -> pd.DataFrame:
    """Keep the selection and add display columns: the change in display units, and whether to show it."""
    frame = frame[frame.weather_condition.isin(conditions) & frame.pickup_borough.isin(boroughs)].copy()
    frame["change"] = frame[spec["change"]] * spec["scale"]
    frame["shown"] = frame[spec["value"]].notna() & ~(frame[spec["thin"]] & hide_thin)
    frame["change_label"] = [spec["label"](v) if ok and pd.notna(v) else "too few" for v, ok in zip(frame.change, frame.shown)]
    frame["value_text"] = [spec["text"](v) if ok else "too few" for v, ok in zip(frame[spec["value"]], frame.shown)]
    return frame


def drop_empty_boroughs(frame: pd.DataFrame) -> tuple[pd.DataFrame, str]:
    """With thin samples hidden, leave out boroughs that have no number to show, and name them instead."""
    if not hide_thin or frame.empty:
        return frame, ""
    has_number = frame.groupby("pickup_borough").shown.transform("any")
    left_out = [b for b in order if b in set(frame.pickup_borough[~has_number])]
    note = f" Left out, too few {spec['counts']}: {', '.join(left_out)}." if left_out else ""
    return frame[has_number], note


def tooltip(*extra: alt.Tooltip) -> list[alt.Tooltip]:
    return [alt.Tooltip("pickup_borough:N", title="Borough"), *extra,
            alt.Tooltip("value_text:N", title=measure), alt.Tooltip("change_label:N", title="Change vs dry"),
            alt.Tooltip("n_hours:Q", title="Hours"), alt.Tooltip("trip_count:Q", title="Trips", format=",")]


borough_axis = alt.Axis(labelColor=INK, labelFontSize=13, ticks=False, domain=False)

# ---- 1. Which boroughs feel it? ----------------------------------------------------------------
st.subheader(f"Which boroughs feel the {condition}?")
bars, left_out = drop_empty_boroughs(prepare(whole_day[whole_day.day_type == day_type], (condition,)))
bar_rows = [b for b in order if b in set(bars.pickup_borough)]
st.caption(f"{measure} in {condition} vs dry weather, {DAY_TYPES[day_type].lower()}, all hours of the day. "
           "Green: higher than when dry. Red: lower." + left_out)
bars["bar"] = bars.change.where(bars.shown, 0)
span = max(bars.bar.abs().fillna(0).max() if len(bars) else 0, spec["limit"] / 3) * 1.25
bars["label_at"] = bars.bar + bars.bar.map(lambda v: 1 if v >= 0 else -1) * span * 0.07  # just past the end of the bar
bar_base = alt.Chart(bars).encode(y=alt.Y("pickup_borough:N", sort=bar_rows, title=None, axis=borough_axis),
                                  tooltip=tooltip(alt.Tooltip("n_days:Q", title=f"Days with {condition}")))
if not bar_rows:
    st.info("No selected borough has enough trips for this.")
else:
    draw(alt.layer(
        bar_base.mark_bar(size=22, cornerRadius=3).encode(
            x=alt.X("bar:Q", title=None, scale=alt.Scale(domain=[-span, span]), axis=alt.Axis(format=spec["change_fmt"], tickCount=6)),
            color=alt.condition("datum.bar >= 0", alt.value(UP), alt.value(DOWN))),
        bar_base.mark_text(fontSize=12, color=INK).encode(x="label_at:Q", text="change_label:N"),
        alt.Chart(pd.DataFrame({"bar": [0]})).mark_rule(color=MUTED).encode(x="bar:Q"),
    ).properties(height=48 * max(len(bar_rows), 1) + 30))

# ---- 2. When in the day? -----------------------------------------------------------------------
st.subheader(f"When in the day does {condition} matter?")
# Always all days: split by day type, too few rain or snow days remain per block. The 'all' rows still
# compare weekdays and weekends each with their own dry baseline.
grid, left_out = drop_empty_boroughs(prepare(blocks[blocks.day_type == "all"], (condition,)))
grid_rows = [b for b in order if b in set(grid.pickup_borough)]
n_days = whole_day[(whole_day.day_type == "all") & (whole_day.weather_condition == condition)].n_days.max()
st.caption(f"{measure} in {condition} vs dry weather in four-hour blocks, over all days: {condition} fell on only {n_days} days, "
           "too few to split by kind of day or to read single hours. Weekdays and weekends are each still compared with "
           f"their own dry weather. Blank: no {condition} in that block." + left_out)
grid["block"] = grid.time_of_day.map(TIME_OF_DAY)
cell = alt.Chart(grid).encode(
    x=alt.X("block:N", title=None, scale=alt.Scale(domain=list(TIME_OF_DAY.values())),
            axis=alt.Axis(orient="top", labelAngle=0, ticks=False, domain=False, labelColor=INK, labelFontSize=12)),
    y=alt.Y("pickup_borough:N", sort=grid_rows, title=None, axis=borough_axis),
    tooltip=tooltip(alt.Tooltip("block:N", title="Time of day"), alt.Tooltip("n_days:Q", title=f"Days with {condition}")),
)
colour = alt.Color("change:Q", scale=alt.Scale(domain=[-spec["limit"], 0, spec["limit"]], range=[DOWN, MIDDLE, UP], clamp=True),
                   legend=alt.Legend(title=f"Change vs dry (colour stops at ±{spec['label'](spec['limit']).lstrip('+')})",
                                     orient="bottom", direction="horizontal", format=spec["change_fmt"], gradientLength=260,
                                     titleColor=MUTED, titleFontWeight="normal", titleLimit=400))
if not grid_rows:
    st.info("No selected borough has enough trips for this.")
else:
    draw(alt.layer(
        cell.mark_rect(color=THIN, stroke="white", strokeWidth=3, cornerRadius=4),  # every cell starts grey...
        cell.transform_filter("datum.shown").mark_rect(stroke="white", strokeWidth=3, cornerRadius=4).encode(color=colour),  # ...shown ones get colour
        cell.mark_text(fontSize=13, fontWeight="bold").encode(  # white text only on the deep green end
            text="change_label:N", color=alt.condition(f"datum.shown && datum.change > {0.6 * spec['limit']}", alt.value("white"), alt.value(INK))),
    ).properties(height=52 * max(len(grid_rows), 1) + 110))

# ---- 3. Borough close-up -----------------------------------------------------------------------
st.subheader("Borough close-up, hour by hour")
focus = st.selectbox("Borough", order)
row = whole_day[(whole_day.pickup_borough == focus) & (whole_day.day_type == day_type) & (whole_day.weather_condition == condition)]
for card, (name, m) in zip(st.columns(3), MEASURES.items()):
    r = row.iloc[0] if len(row) else None
    if r is None or pd.isna(r[m["value"]]) or (r[m["thin"]] and hide_thin):
        card.metric(f"{name} in {condition}", "too few", border=True,
                    help=f"Fewer than {run.min_days} days with {condition} or {run.min_trips} trips behind this number.")
    else:
        card.metric(f"{name} in {condition}", m["text"](r[m["value"]]), f"{m['label'](r[m['change']] * m['scale'])} vs dry", border=True)
if len(row):
    r = row.iloc[0]
    st.caption(f"{focus}, {DAY_TYPES[day_type].lower()}: {r.n_hours:,} {condition} hours on {r.n_days} days, {r.trip_count:,} trips, "
               f"{r.tip_trip_count:,} of them metered card trips. Below, the same measure hour by hour, dry vs {condition}.")

day_types = ["weekday", "weekend_or_holiday"] if day_type == "all" else [day_type]
hourly = prepare(cells[(cells.pickup_borough == focus) & cells.day_type.isin(day_types)], ("dry", condition))
hourly["value"] = hourly[spec["value"]].where(hourly.shown)  # a hidden value breaks the line instead of bridging the gap
shown_values = hourly.value.dropna()
y_domain = [0 if measure == "Trips per hour" else shown_values.min(), shown_values.max()] if len(shown_values) else [0, 1]
for column, kind in zip(st.columns(len(day_types)), day_types):
    base = alt.Chart(hourly[hourly.day_type == kind]).encode(
        x=alt.X("hour_of_day:Q", title="Hour of day (pickup)", scale=alt.Scale(domain=[0, 23], nice=False),
                axis=alt.Axis(values=list(range(24)))),
        y=alt.Y("value:Q", title=None, scale=alt.Scale(domain=y_domain), axis=alt.Axis(format=spec["axis_fmt"])),
        color=alt.Color("weather_condition:N", title=None, legend=alt.Legend(orient="top"),
                        scale=alt.Scale(domain=["dry", condition], range=[WEATHER["dry"], WEATHER[condition]])),
    )
    title = alt.TitleParams(DAY_TYPES[kind] if len(day_types) > 1 else "", anchor="start", color=INK, fontSize=13)
    with column:
        draw(alt.layer(
            base.mark_line(strokeWidth=2.5, invalid="break-paths-filter-domains"),
            base.mark_point(filled=True, size=60).encode(tooltip=tooltip(alt.Tooltip("hour_of_day:Q", title="Hour"),
                                                                         alt.Tooltip("weather_condition:N", title="Weather"))),
        ).properties(title=title, height=300))

# ---- How to read it, and the data --------------------------------------------------------------
with st.expander("How to read this page"):
    st.markdown(f"""
- **Rain and snow.** An hour is *snow* if at least {run.snow_cm_per_hour} cm of snow fell in it, else *rain* if at least
  {run.rain_mm_per_hour} mm of rain fell, else *dry*. Weather is one modelled grid point for the whole city.
- **Same hour, same kind of day.** Each hour is compared with dry weather in the same borough, hour of day and day type
  (weekday, or weekend and holiday). *All days* adds the day types up, each against its own baseline.
- **Trips per hour** counts every valid trip, so it is realised demand: in a storm fewer cabs drive too.
- **Metered fare** is the average fare of trips with a meter tariff (rate codes 1 to 6). Flex fares and rate code 99
  trips are priced differently and left out; flex fares become far more common in snow.
- **Tip %** is card tips over card fares on metered trips. Cash tips are never recorded; tips above the fare are left out.
- **Thin samples** rest on fewer than {run.min_days} days with the weather or {run.min_trips} trips, and are hidden.
- **Colours:** orange dry, blue rain, purple snow. Green and red mark higher or lower than dry, always with a sign.
""")
with st.expander("The numbers behind the heatmap"):
    st.dataframe(grid.sort_values(["pickup_borough", "time_of_day"])[
        ["pickup_borough", "block", "value_text", "change_label", "n_days", "n_hours", "trip_count", spec["thin"]]],
        hide_index=True, width="stretch",
        column_config={"pickup_borough": "Borough", "block": "Time of day", "value_text": f"{measure} in {condition}",
                       "change_label": "Change vs dry", "n_days": "Days", "n_hours": "Hours", "trip_count": "Trips",
                       spec["thin"]: "Thin sample"})
