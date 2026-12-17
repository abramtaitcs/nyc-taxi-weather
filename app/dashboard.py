"""The analytics page: how does weather affect taxi demand, average fare and tip percentage,
by pickup borough and hour of day?

It reads only the small Parquet extract in app/data/ (written by el/publish.py). Every number
is computed in dbt; this page filters, reshapes and draws.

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
WEATHER = {"dry": "#f47230", "rain": "#257de0", "snow": "#00b894"}  # orange, blue, green
UP, DOWN, MIDDLE, THIN = "#117a58", "#f4736f", "#f1f1f1", "#dcdcdc"  # change vs dry: rise, fall, none, too thin
INK, MUTED, GRID = "#1f2933", "#5f6b76", "#e9e9e9"

DAY_TYPES = {"all": "All days", "weekday": "Weekdays", "weekend_or_holiday": "Weekends & holidays"}
# Per measure: value column, change column, how to scale a change, axis formats, and text for a value and a change.
MEASURES = {
    "Trips per hour": dict(value="trips_per_hour", change="demand_change_vs_dry", scale=1, change_fmt="+.0%", value_fmt=",.0f",
                           text=lambda v: f"{v:,.0f}", label=lambda v: f"{v:+.1%}"),
    "Average fare": dict(value="avg_fare", change="avg_fare_change_vs_dry", scale=1, change_fmt="+$.2f", value_fmt="$.2f",
                         text=lambda v: f"${v:.2f}", label=lambda v: f"{'+' if v >= 0 else '-'}${abs(v):.2f}"),  # ASCII sign: Streamlit colours a delta by its leading "-"
    "Tip %": dict(value="tip_pct", change="tip_pct_change_vs_dry", scale=100, change_fmt="+.1f", value_fmt=".1%",
                  text=lambda v: f"{v:.1%}", label=lambda v: f"{v:+.2f} pts"),
}
MIN_BOROUGH_TRIPS, MIN_CELL_TRIPS = 1_000, 50  # below these a number is noise, shown grey
TIME_OF_DAY = ["00-04", "04-08", "08-12", "12-16", "16-20", "20-24"]  # dbt's four-hour blocks, in order
TIME_LABELS = ["Night 0–4", "Early 4–8", "Morning 8–12", "Afternoon 12–16", "Evening 16–20", "Late 20–24"]

st.set_page_config(page_title="NYC taxis and weather", page_icon=":material/local_taxi:", layout="wide")


@st.cache_data
def load(name: str) -> pd.DataFrame:
    return pd.read_parquet(DATA / f"{name}.parquet")


def styled(chart: alt.TopLevelMixin) -> alt.TopLevelMixin:
    """One quiet look for every chart: recessive axes and grid, text in ink, not in series colours."""
    return (
        chart.configure(font="Source Sans Pro, sans-serif")
        .configure_view(stroke=None)
        .configure_axis(labelColor=MUTED, titleColor=MUTED, labelFontSize=12, titleFontSize=12, titleFontWeight="normal",
                        gridColor=GRID, domainColor=GRID, tickColor=GRID)
        .configure_legend(labelColor=INK, titleColor=MUTED, labelFontSize=12, titleFontSize=12, titleFontWeight="normal")
        .configure_header(labelColor=INK, labelFontSize=13, labelFontWeight="bold", labelAnchor="start", labelAngle=0)
    )


def draw(chart: alt.TopLevelMixin) -> None:
    st.altair_chart(styled(chart), theme=None, width="stretch")


st.title("How does weather change NYC taxi demand, fares and tips?")
if not (DATA / "rpt_weather_impact.parquet").exists():
    st.error("No data yet. Build it with `uv run python run.py all`, then reload this page.")
    st.stop()

cells, summary, run = load("rpt_weather_impact"), load("rpt_weather_impact_summary"), load("run_summary").iloc[0]
whole_day = summary[summary.time_of_day == "all"]   # borough bars and headline cards
blocks = summary[summary.time_of_day != "all"]       # the time-of-day heatmap
last_day = run.window_end - pd.Timedelta(days=1)
st.caption(
    f"Yellow taxi pickups, {run.window_start:%d %b %Y} to {last_day:%d %b %Y}: {run.valid_trips:,} trips "
    f"({run.rejected_records:,} bad records rejected). Every number compares rain or snow with **dry weather in the "
    "same hour of day, on the same kind of day**, so a Sunday storm at 3 a.m. is not compared with a weekday rush hour."
)

# ---- Filter bar --------------------------------------------------------------------------------
by_volume = whole_day[whole_day.day_type == "all"].groupby("pickup_borough").trip_count.sum().sort_values(ascending=False)
all_boroughs = list(by_volume.index)
with st.container(border=True):
    weather_col, measure_col, days_col = st.columns([1.1, 1.7, 2.1])
    condition = weather_col.segmented_control("Compare with dry", ["rain", "snow"], default="rain", format_func=str.title) or "rain"
    measure = measure_col.segmented_control("Measure", list(MEASURES), default="Trips per hour") or "Trips per hour"
    day_type = days_col.segmented_control("Days", list(DAY_TYPES), default="all", format_func=DAY_TYPES.get) or "all"
    boroughs_col, thin_col = st.columns([5, 1.3], vertical_alignment="bottom")
    boroughs = boroughs_col.multiselect(
        "Pickup boroughs", all_boroughs, default=[b for b in all_boroughs if by_volume[b] >= 50_000] or all_boroughs,
        help="Staten Island, EWR and Unknown average under one pickup an hour: their numbers are noise.",
    ) or all_boroughs
    hide_thin = thin_col.toggle("Hide thin samples", value=True,
                                help=f"Grey out numbers built on under 3 observed hours or {MIN_CELL_TRIPS} trips, tips on under 500 "
                                     f"card trips, and boroughs with under {MIN_BOROUGH_TRIPS:,} trips in the weather type.")

spec = MEASURES[measure]
order = [b for b in all_boroughs if b in boroughs]
day_types = ["weekday", "weekend_or_holiday"] if day_type == "all" else [day_type]


def with_change(frame: pd.DataFrame) -> pd.DataFrame:
    """Add the change in display units, its sign and its label (presentation only)."""
    frame = frame.copy()
    frame["change"] = frame[spec["change"]] * spec["scale"]
    frame["direction"] = frame.change.map(lambda v: "rise" if v >= 0 else "fall")
    frame["change_label"] = frame.change.map(lambda v: "n/a" if pd.isna(v) else spec["label"](v))
    frame["day_label"] = frame.day_type.map(DAY_TYPES)
    return frame


# ---- 1. Which boroughs feel it? ----------------------------------------------------------------
st.subheader(f"Which boroughs feel the {condition}?")
st.caption(f"{measure} in {condition} vs dry weather, {DAY_TYPES[day_type].lower()}, all hours. "
           "Green: higher than in dry weather. Red: lower.")
bars = with_change(whole_day[(whole_day.weather_condition == condition) & (whole_day.day_type == day_type)
                             & whole_day.pickup_borough.isin(boroughs)].dropna(subset=[spec["change"]]))
bars["is_thin"] = (bars.trip_count < MIN_BOROUGH_TRIPS) | ((measure == "Tip %") & bars.is_tip_low_sample)
if hide_thin:
    bars.loc[bars.is_thin, "direction"] = "thin"
    bars.loc[bars.is_thin, "change_label"] = bars.loc[bars.is_thin, "change_label"] + "  (thin sample)"
span = max(bars.change.abs().max() if len(bars) else 0, 1e-9) * 1.45  # room for the labels on both sides
bar_base = alt.Chart(bars).encode(
    y=alt.Y("pickup_borough:N", sort=order, title=None, axis=alt.Axis(labelColor=INK, labelFontSize=13, ticks=False, domain=False)),
    x=alt.X("change:Q", title=None, axis=alt.Axis(format=spec["change_fmt"], tickCount=6), scale=alt.Scale(domain=[-span, span])),
    tooltip=[alt.Tooltip("pickup_borough:N", title="Borough"), alt.Tooltip("change_label:N", title="Change vs dry"),
             alt.Tooltip(f"{spec['value']}:Q", title=f"{measure} in {condition}", format=spec["value_fmt"]),
             alt.Tooltip("n_days:Q", title=f"Days with {condition}"), alt.Tooltip("n_hours:Q", title="Hours"),
             alt.Tooltip("trip_count:Q", title="Trips", format=",")],
)
colour = alt.Color("direction:N", scale=alt.Scale(domain=["rise", "fall", "thin"], range=[UP, DOWN, THIN]), legend=None)
rising = bar_base.transform_filter("datum.change >= 0").mark_bar(size=20, cornerRadiusTopRight=4, cornerRadiusBottomRight=4)
falling = bar_base.transform_filter("datum.change < 0").mark_bar(size=20, cornerRadiusTopLeft=4, cornerRadiusBottomLeft=4)
labels_right = bar_base.transform_filter("datum.change >= 0").mark_text(align="left", dx=6, color=INK, fontSize=12)
labels_left = bar_base.transform_filter("datum.change < 0").mark_text(align="right", dx=-6, color=INK, fontSize=12)
zero = alt.Chart(pd.DataFrame({"change": [0]})).mark_rule(color=MUTED, strokeWidth=1).encode(x="change:Q")
draw(alt.layer(rising.encode(color=colour), falling.encode(color=colour), labels_right.encode(text="change_label:N"),
               labels_left.encode(text="change_label:N"), zero).properties(height=46 * max(len(bars), 1)))

# ---- 2. When in the day? -----------------------------------------------------------------------
st.subheader(f"When in the day does {condition} matter?")
# Four-hour blocks, not single hours: rain fell in 80 hours and snow in 115, so one hour of the day
# holds only a handful of them. Each block is still compared hour by hour with dry weather.
grid = with_change(blocks[(blocks.weather_condition == condition) & (blocks.day_type == day_type) & blocks.pickup_borough.isin(boroughs)])
grid["block"] = grid.time_of_day.map(TIME_OF_DAY.index)  # 0..5, so each cell spans [block, block + 1) on a continuous axis
grid["block_end"], grid["block_mid"] = grid.block + 1, grid.block + 0.5
grid["block_label"] = grid.block.map(lambda b: TIME_LABELS[b])
grid["is_thin"] = grid.is_low_sample | (grid.trip_count < MIN_CELL_TRIPS) | ((measure == "Tip %") & grid.is_tip_low_sample)
if hide_thin:
    grid.loc[grid.is_thin, "change_label"] = "too few"
shown = grid[~grid.is_thin] if hide_thin else grid
cap = max(shown.change.abs().max() if shown.change.notna().any() else 0, 1e-6)  # the strongest cell gets the full colour
# Dark text everywhere except on the deep green end; the red end is light enough for dark text.
grid["text_colour"] = [MUTED if (thin and hide_thin) or pd.isna(v) else ("white" if v > 0.55 * cap else INK)
                       for v, thin in zip(grid.change, grid.is_thin)]
st.caption(f"{measure} in {condition} vs dry weather in the same hours, {DAY_TYPES[day_type].lower()}, in four-hour blocks. "
           f"Grey: too few hours or trips to say. Blank: no {condition} in that block. Hover for the sample behind each cell.")
cell_base = alt.Chart().encode(
    x=alt.X("block:Q", title=None, scale=alt.Scale(domain=[0, len(TIME_OF_DAY)], nice=False),
            axis=alt.Axis(values=[b + 0.5 for b in range(len(TIME_OF_DAY))], grid=False, ticks=False, domain=False, labelFontSize=12,
                          labelColor=INK, labelExpr=f"{TIME_LABELS}[floor(datum.value)]", orient="top")),
    x2="block_end:Q",
    y=alt.Y("pickup_borough:N", sort=order, title=None, axis=alt.Axis(labelColor=INK, labelFontSize=13, ticks=False, domain=False)),
    tooltip=[alt.Tooltip("pickup_borough:N", title="Borough"), alt.Tooltip("block_label:N", title="Time of day"),
             alt.Tooltip("change_label:N", title="Change vs dry"),
             alt.Tooltip(f"{spec['value']}:Q", title=f"{measure} in {condition}", format=spec["value_fmt"]),
             alt.Tooltip(f"expected_{spec['value']}:Q", title="Dry weather, same hours", format=spec["value_fmt"]),
             alt.Tooltip("n_days:Q", title=f"Days with {condition}"), alt.Tooltip("n_hours:Q", title="Hours"),
             alt.Tooltip("trip_count:Q", title="Trips", format=",")],
)
background = cell_base.mark_rect(color=THIN, stroke="white", strokeWidth=3, cornerRadius=4)
coloured = cell_base.transform_filter("isValid(datum.change)" + (" && !datum.is_thin" if hide_thin else "")).mark_rect(
    stroke="white", strokeWidth=3, cornerRadius=4).encode(
    color=alt.Color("change:Q", title=None, legend=None, scale=alt.Scale(domain=[-cap, 0, cap], range=[DOWN, MIDDLE, UP], clamp=True)),
    opacity=alt.condition("datum.is_thin", alt.value(0.45), alt.value(1.0)))
values = cell_base.mark_text(fontSize=13, fontWeight="bold").encode(
    x=alt.X("block_mid:Q"), text="change_label:N", color=alt.Color("text_colour:N", scale=None))
draw(alt.layer(background, coloured, values, data=grid).properties(height=52 * max(len(order), 1) + 40))  # height includes the axis

# ---- 3. Borough close-up -----------------------------------------------------------------------
st.subheader("Borough close-up")
focus_col, hours_col = st.columns([2, 3])
focus = focus_col.selectbox("Borough", order, index=0)
hours = hours_col.slider("Hours of day in the chart below", 0, 23, (0, 23))
row = whole_day[(whole_day.pickup_borough == focus) & (whole_day.day_type == day_type) & (whole_day.weather_condition == condition)]
cards = st.columns(3)
for card, (name, m) in zip(cards, MEASURES.items()):
    if row.empty or pd.isna(row.iloc[0][m["value"]]) or (name == "Tip %" and row.iloc[0].is_tip_low_sample):
        card.metric(f"{name} in {condition}", "n/a", border=True, help="Too few trips to say.")
        continue
    r = row.iloc[0]
    card.metric(f"{name} in {condition}", m["text"](r[m["value"]]), f"{m['label'](r[m['change']] * m['scale'])} vs dry", border=True)
if not row.empty:
    r = row.iloc[0]
    st.caption(f"{focus}, {DAY_TYPES[day_type].lower()}: {r.n_hours:,} {condition} hours on {r.n_days} days, {r.trip_count:,} trips, "
               f"{r.tip_trip_count:,} of them card trips with a recorded tip. Below: the same measure through the day.")

profile = cells[(cells.pickup_borough == focus) & cells.day_type.isin(day_types) & cells.weather_condition.isin(["dry", condition])
                & cells.hour_of_day.between(*hours)].copy()
profile["is_thin"] = profile.is_low_sample | (profile.trip_count < MIN_CELL_TRIPS) | ((measure == "Tip %") & profile.is_tip_low_sample)
if hide_thin:  # blank the value rather than drop the row, so the line breaks instead of bridging the gap
    profile.loc[profile.is_thin, spec["value"]] = None
values = profile[spec["value"]].dropna()
y_domain = [values.min(), values.max()] if len(values) else [0, 1]
if measure == "Trips per hour":
    y_domain[0] = 0


def profile_chart(frame: pd.DataFrame, title: str) -> alt.LayerChart:
    """Dry vs the chosen weather through the day, with a crosshair that reads both at once."""
    hover = alt.selection_point(fields=["hour_of_day"], nearest=True, on="pointerover", empty=False, clear="pointerout")
    x = alt.X("hour_of_day:Q", title="Hour of day (pickup)", scale=alt.Scale(domain=list(hours), nice=False),
              axis=alt.Axis(tickMinStep=1, values=list(range(hours[0], hours[1] + 1))))
    y = alt.Y(f"{spec['value']}:Q", title=None, scale=alt.Scale(domain=y_domain, zero=measure == "Trips per hour"),
              axis=alt.Axis(format=spec["value_fmt"], tickCount=5))
    colour = alt.Color("weather_condition:N", title=None, legend=alt.Legend(orient="top", symbolType="stroke", symbolStrokeWidth=3),
                       scale=alt.Scale(domain=["dry", condition], range=[WEATHER["dry"], WEATHER[condition]]))
    base = alt.Chart(frame).encode(x=x)
    lines = base.mark_line(strokeWidth=2.5, invalid="break-paths-filter-domains").encode(y=y, color=colour)
    points = base.mark_point(filled=True, size=55).encode(y=y, color=colour,
                                                          opacity=alt.condition("datum.is_thin", alt.value(0.3), alt.value(1.0)))
    # One row per hour with both values as text, so the crosshair reads dry and the chosen weather at once.
    by_hour = frame.set_index(["hour_of_day", "weather_condition"])
    wide = pd.DataFrame({"hour_of_day": sorted(frame.hour_of_day.unique())})
    for name in ("dry", condition):
        wide[name] = wide.hour_of_day.map(lambda h: by_hour.value_text.get((h, name), f"no {name} at this hour"))
    wide["change_label"] = wide.hour_of_day.map(lambda h: by_hour.change_label.get((h, condition), "n/a"))
    rule = alt.Chart(wide).mark_rule(color=MUTED, strokeWidth=1).encode(
        x=x.copy(), opacity=alt.condition(hover, alt.value(0.7), alt.value(0)),
        tooltip=[alt.Tooltip("hour_of_day:Q", title="Hour"), alt.Tooltip("dry:N", title="Dry"),
                 alt.Tooltip(f"{condition}:N", title=condition.title()), alt.Tooltip("change_label:N", title="Change vs dry")],
    ).add_params(hover)
    return alt.layer(lines, points, rule).properties(title=alt.TitleParams(title, anchor="start", color=INK, fontSize=13), height=300)


profile = with_change(profile)
profile["value_text"] = profile[spec["value"]].map(lambda v: "too few to say" if pd.isna(v) else spec["text"](v))
if hide_thin:
    profile.loc[profile.is_thin, "change_label"] = "too few to say"
columns = st.columns(len(day_types))
for column, kind in zip(columns, day_types):
    with column:
        draw(profile_chart(profile[profile.day_type == kind], DAY_TYPES[kind] if len(day_types) > 1 else ""))

# ---- How to read it, and the data --------------------------------------------------------------
with st.expander("How to read this page"):
    st.markdown(
        """
- **Same hour, same kind of day.** Each weather type is compared with dry weather in the same borough, hour of day
  and day type (weekday, or weekend and holiday). *All days* adds the two day types up, each against its own baseline.
- **Demand** counts every valid trip, so it is realised demand: in a storm fewer cabs drive too.
- **Average fare** is the metered fare. Flex-fare trips are priced differently and are left out; their share rises in snow.
- **Tip %** is card tips over card fares. Cash tips are never recorded, rate code 99 trips never record a tip, and tips
  larger than the fare are left out.
- **Thin samples** are greyed: numbers built on under 3 observed hours or 50 trips, tips on under 500 card trips,
  boroughs with under 1,000 trips in the weather type. Rain comes from 17 days and snow from 19, which is why the
  heatmap uses four-hour blocks and why single hours in the close-up chart need care.
- **Weather** is one modelled grid point for the whole city. Colours: orange dry, blue rain, green snow; green and red
  mark a rise or a fall vs dry, always printed with a sign.
"""
    )
with st.expander("The numbers behind the heatmap"):
    table = grid.sort_values(["pickup_borough", "block"])[["pickup_borough", "block_label", spec["value"], f"expected_{spec['value']}",
                                                           "change_label", "n_days", "n_hours", "trip_count", "is_thin"]]
    st.dataframe(table, hide_index=True, width="stretch", column_config={
        "pickup_borough": "Borough", "block_label": "Time of day",
        spec["value"]: st.column_config.NumberColumn(f"{measure} in {condition}", format="%.3f"),
        f"expected_{spec['value']}": st.column_config.NumberColumn("Dry weather, same hours", format="%.3f"),
        "change_label": "Change vs dry", "n_days": "Days", "n_hours": "Hours", "trip_count": "Trips", "is_thin": "Thin sample"})
    st.download_button("Download as CSV", table.to_csv(index=False), file_name=f"weather_{condition}_{measure}.csv".replace(" ", "_"),
                       mime="text/csv")
