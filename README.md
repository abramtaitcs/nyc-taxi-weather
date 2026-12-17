# NYC taxis and weather

**How does weather affect NYC yellow taxi demand, average fare and tip percentage, by pickup borough
and hour of day?** A Python loader pulls three months of trips (December 2025 to February 2026), the
taxi zone lookup and hourly weather into DuckDB. dbt models them in bronze, silver and gold layers,
and a one-page Streamlit app shows the answer.

**Live page: https://nyc-taxi-weather-abram.streamlit.app/** (Streamlit's free tier puts idle apps to
sleep, so the first visit may show a short wake-up screen.)

[![ci](https://github.com/abramtaitcs/nyc-taxi-weather/actions/workflows/ci.yml/badge.svg)](https://github.com/abramtaitcs/nyc-taxi-weather/actions/workflows/ci.yml)

## The answer

Each rain or snow hour is compared with **dry weather in the same borough, hour of day and kind of
day** (weekday, or weekend and holiday). The table covers all days and all hours.

| Pickup borough | Trips per hour, rain | Trips per hour, snow | Metered fare, snow | Tip %, snow |
|---|---|---|---|---|
| Manhattan (86% of trips) | **+6.8%** | **−31.9%** | −$0.54 | +0.4 pts |
| Queens (9%) | +3.2% | **−31.1%** | +$0.23 | −0.4 pts |
| Brooklyn (4%) | −5.5% | −16.6% | −$0.20* | +0.1 pts* |
| Bronx (1%) | −4.9% | −8.0% | too few trips | too few trips |

\* Only 6.5% of Brooklyn's pickups are metered (most are flex fares or rate code 99), so its fare and
tip rest on about 1,300 and 900 trips. In the Bronx it is 3.3%: too few to say.

- **Snow removes about a third of trips** in Manhattan and Queens. The drop is largest in the
  afternoon and evening (Manhattan −37.5% from 12:00 to 16:00) and smallest early in the morning
  (−16.3% from 04:00 to 08:00).
- **Rain adds trips in Manhattan,** +11.3% on weekdays. By time of day the lift is clearest in the
  afternoon (+13.0% from 12:00 to 16:00, over 7 days).
- **How hard it falls matters more than whether it falls:**

  | Hour's weather | Manhattan | Queens |
  |---|---|---|
  | Light snow (under 0.5 cm an hour) | −16.6% | −18.1% |
  | Moderate snow (0.5 to 1 cm) | −45.2% | −40.0% |
  | Heavy snow (1 cm or more) | −57.6% | −55.5% |
  | Light rain (under 1 mm an hour) | −0.6% | −0.8% |
  | Heavy rain (1 mm or more) | +17.6% | +8.5% |

- **Fares and tips barely move.** Metered fares change by 60 cents or less and tips by under a
  point. But riders book differently in snow: within each kind of day, flex fares rise by 7 to 9
  points of trips (weekdays 26.7% to 35.8%). With flex fares counted, Manhattan's snow fare change
  is +$0.40 instead of −$0.54.
- **Limits.**
  - The rain comes from 17 days and the snow from 19.
  - Manhattan's weekday snow figure (−51.5%) rests on 7 days, mostly the blizzard's second day
    (23 February) and 26 December.
  - The strongest trips-per-hour cell on the page's time-of-day chart, Manhattan night rain at
    +52.5%, rests on 4 nights.
  - The holiday weeks (22 December to 2 January) are quiet even when dry. Without them the headline
    barely moves (Manhattan snow −33.0%, rain +7.7%), but weekday snow goes from −51.5% to −65.4%.
  - A storm cuts the supply of cabs as well as demand.

## Run it

You need [git](https://git-scm.com/) and [uv](https://docs.astral.sh/uv/). These five commands work
the same in bash, zsh, PowerShell and cmd.exe:

```bash
git clone https://github.com/abramtaitcs/nyc-taxi-weather.git
cd nyc-taxi-weather
uv sync --frozen
uv run python run.py all
uv run python run.py dashboard
```

| Command | What it does |
|---|---|
| `run.py all` | Downloads about 197 MB, loads bronze, runs `dbt build` (models and tests), then publishes the page's extract. It takes under a minute after the download; a second run downloads nothing. |
| `run.py dashboard` | Opens the page locally. |
| `run.py smoke` | Offline end-to-end test on synthetic data, about 10 seconds. |
| `run.py profile` | Prints the data-quality findings. |
| `run.py intensity` | Prints the "how hard it falls" table. |
| `run.py docs` | Builds the dbt docs site, with lineage. |

The weather API is free for non-commercial use but limits requests per IP address per day. If it
refuses, the loader prints its reason. Try again later or from another network.

## How it works

```
TLC trip files (Parquet) ─┐
Zone lookup (CSV) ────────┼─ el/load.py ─> data/landing/ ─> bronze.* (DuckDB, raw as loaded)
Open-Meteo (JSON) ────────┘                                    │  dbt
   silver: int_load_window, int_yellow_trips_classified ─> stg_yellow_trips + trips_rejected,
           dq_trips_profile, stg_taxi_zones, stg_weather_hourly
   gold:   dim_zone, dim_weather_hour, fct_trips ─> mart_borough_hour
           ─> rpt_weather_impact, rpt_weather_impact_summary, rpt_run_summary
                                                               │
   el/publish.py ─> app/data/*.parquet (110 KB) ─> app/dashboard.py (Streamlit)
```

| Model | Layer | One row per | Key |
|---|---|---|---|
| `bronze.*` | bronze | row as delivered, plus source file and load time (dbt sources) | none |
| `int_yellow_trips_classified` | silver | bronze trip row, with `reject_reason` (NULL means valid) | none |
| `stg_yellow_trips` / `trips_rejected` | silver | the valid and the rejected rows of the table above | `trip_id` / none |
| `stg_weather_hourly` | silver | New York hour of the window | `weather_hour` |
| `dim_zone`, `dim_weather_hour` | gold | zone; hour (weather, calendar, four-hour block) | `location_id`, `weather_hour` |
| `fct_trips` | gold | valid trip, with `is_fare_valid` and `is_tip_eligible` | `trip_id` |
| `mart_borough_hour` | gold | pickup borough and hour, including hours with no trips | both |
| `rpt_weather_impact` | gold | borough, day type, hour of day, weather | those four |
| `rpt_weather_impact_summary` | gold | borough, day type (or all), four-hour block (or all), weather | those four |

- **`trip_id`** is an md5 of all 20 source columns, because the source has no trip identifier.
- **The window** is set by the loader's `--start` and `--months`: bronze loads only those months.
- **The page** reads only the published extract and does no arithmetic. Every number, flag and
  threshold comes from dbt.

## Definitions

| Term | Meaning |
|---|---|
| Snow / rain / dry hour | At least 0.1 cm of snow fell in the hour; otherwise at least 0.2 mm of rain; otherwise dry. Weather is one modelled grid point for the whole city. |
| Change vs dry | Observed value against dry weather in the same borough, hour of day and day type. "All days" and "all hours" add the parts up, each against its own baseline. |
| Trips per hour | Every valid trip, including hours with none: realised demand. |
| Metered fare | Average fare of trips with a meter tariff (rate codes 1 to 6). |
| Tip % | Card tips over card fares, on metered trips; tips above the fare are left out. |
| Thin sample | Fewer than 3 days with the weather, or fewer than 500 trips behind the number (500 trips move about 4.5% by chance alone). The page hides these, and leaves out a borough that has no number to show. |

The thresholds are dbt vars in `transform/dbt_project.yml`.

## What the data contained

11,429,761 rows were loaded. 116,206 (1.02%) were rejected to `trips_rejected` with a reason, and
none was deleted. 11,313,555 valid trips remain.

**The principle:** reject a row only if it is not a separate trip inside the window. Keep every other
odd row as demand, and leave it out only of the measure it would distort.

| Finding | Rows | Handling |
|---|---|---|
| Negative amounts: reversal rows for disputes, no-charge and cash | 116,193 | Rejected. 89.5% exactly mirror a kept trip. |
| Pickup outside the window; exact duplicates | 13; 0 | Rejected. |
| Dropoff equal to pickup: every one of vendor 7's 142,362 trips | 143,683 | Kept, with no duration. Distances and fares are normal. |
| Dropoff more than 12 hours after pickup (1,331 of them at 23 hours, 98% short vendor 2 rides), or before it | 2,750; 4 | Kept, with no duration. No measure uses duration. |
| Flex fares: no rate code, five fields always null, average $26.79 against $20.11 on card | 3,306,764 | Kept for demand, left out of fare and tips. |
| Rate code 99 card trips: almost all vendor 1, a quarter of Brooklyn's trips and nearly half of the Bronx's, about $4 a mile, 99.99% with no tip | 328,634 | Kept for demand, left out of fare and tips. |
| Tip larger than the fare (for example $294.50 on a $3.00 fare) | 13,370 | Kept, left out of tips. |
| Fare of zero or above $500 | 5,168; 173 | Kept, left out of fare and tips. |
| Zero distance, zero passengers, unknown pickup zone | 392,890; 46,412; 18,198 | Kept: still trips. |

Profiling after the first real run changed three rules:

- **Wrong dropoff times.** The first duration rule rejected vendor 7's whole feed. A dbt test now
  fails if any vendor loses more than 10% of its rows.
- **Rate code 99 in tips.** These trips put Bronx tips at 0.3%.
- **Rate code 99 in fares.** These trips made Brooklyn's rain fare change +$1.11; it is −$0.60
  without them.

## Decisions and known gaps

**Choices, and what was rejected**
- **Extract and load:** Python and `requests` into a landing folder with a checksum manifest. dlt and
  Airbyte are too much machinery for three files and one API.
- **Engine:** DuckDB, one local file. Postgres needs a server; Snowflake and BigQuery need
  credentials, which would break the clean-checkout run.
- **Transform:** dbt Core 1.12, and the project also parses under v2. dbt v2 itself sits outside the
  lockfile, and its DuckDB adapter is still maturing.
- **Page:** Streamlit on a 110 KB extract. Evidence would be a second toolchain; Metabase and Superset
  need a server.

**Scale.**
- **At 10x:** DuckDB still copes, with the de-duplication and `fct_trips` built month by month.
- **At 100x:** Iceberg in object storage, a warehouse engine, and an orchestrator for backfills.

**Biggest gaps:** no schedule and no alerting, full rebuilds, a page extract published by hand, and
no environments or access control. Every production area the brief names is covered in the next
section.

**First next step: scheduled monthly loads with freshness, volume and reject-rate alerts.** Today
nothing re-runs the pipeline or notices a late or changed feed, and vendor 7 showed that feeds change
without notice.

## Path to production, area by area

| Area | Today → next |
|---|---|
| Orchestration | Run by hand → a monthly schedule (Dagster) |
| Incremental loads, backfills | Full rebuild in under a minute → one month at a time; a backfill reruns a month |
| Observability | dbt logs → row counts, durations and freshness recorded per run |
| Data quality alerting | A failed test stops the build, but nobody is told → freshness, volume and reject-rate alerts |
| CI/CD | Offline tests on Ubuntu and Windows; extract committed by hand → publish the extract from CI |
| Environments | One local file → dev and prod targets |
| Secrets | None needed → a secrets manager, once there is a warehouse |
| Access control | None → warehouse roles per layer |
| Cost | Free → warehouse budgets and alerts |
| Docs, ownership | dbt docs and this README → a named owner per model, and a runbook |

## Tests

- **`dbt build`** runs 52 data tests and 2 unit tests:
  - keys, relationships and accepted values;
  - bronze rows equal silver plus rejected;
  - no vendor loses over 10% of its rows to rejects;
  - every hour has weather;
  - the mart grid is complete and sums to the fact;
  - each report is unique at its grain;
  - dry weather compared with itself shows no change, for every measure.
- **`run.py smoke`** serves synthetic sources and plants every kind of bad record, plus a known
  weather effect and a day-type effect. It runs the real loader, dbt and the publish step, then
  checks every count to the row. It checks every measure and its change vs dry to the decimal, the
  demand change also per day type and per four-hour block, and the day counts and thin-sample flags
  that decide what the page hides.
  - **Checked by mutation:** removing the flex-fare rule, the rate code 99 rule, the day-type
    comparison or the holiday calendar, or mis-weighting the fare or tip comparison, makes the build
    or the smoke test fail.
- **CI** runs the smoke test, the dbt v2 parse and a headless check of the page, on Ubuntu and Windows.
- **Not caught:**
  - plausible but wrong values;
  - a file that TLC re-publishes;
  - weather-model error (the model shows 19.1 cm of snow on 25 January; about 29 cm was measured);
  - a committed extract that no longer matches the models;
  - a new quirk in a vendor's feed (vendor 7 was found by profiling, not by a test).

## How agents were used

**In short:** I used AI agents to analyse, plan, build and review. Agents also checked their own
work, and I checked myself every finding that changed a rule or a headline number. The commits are
authored by the agent, which wrote the code; my part was direction and checking. An
agent's summary never counted as evidence. A query result, a test run or my own check of the source
did.

**Who did what**

| Delegated to agents | Done myself |
|---|---|
| Analysing the brief and drafting a plan with options and trade-offs | Choosing the scope and approving the plan before any code was written |
| Writing the loader, dbt models, tests, page and docs | Investigating the source connections and the raw data |
| Profiling the data and proposing rules for bad records | Checking findings against the data before accepting a rule change |
| Independent reviews by fresh subagents | Deciding which findings to fix, and re-checking the work against the brief |
| Re-measuring every number in this README | Design calls on the page: the colours, and rejecting a chart that didn't read |

**How I decided.** Agents get breadth and speed: exploring options, drafting, writing code and
repetitive checking. I keep judgement and accountability: what is true about the data, what a metric
means, and what ships. Any change that moves a number in the answer needs evidence I can check myself.

**Practices that worked**

1. **Plan before build.** An agent analysed the brief and wrote a plan. Nothing was built until I
   approved it.
2. **Evidence, not summaries.** Every claim came with a query, a count or a test run I could rerun.
3. **Independent subagent reviews.** Three fresh subagents reviewed everything from scratch:
   - they never saw the builder's reasoning;
   - they were read-only on the repository and ran experiments in a scratch copy;
   - they returned ranked findings with evidence.

   The main agent then re-verified each claim before fixing it.
4. **Tests that are tested.** For the key rules, a mutation check put the bug back and confirmed
   that a test fails.
5. **Synthetic data first, real data second.** Fixtures with planted defects proved the pipeline;
   profiling the real data then showed which assumptions were wrong.
6. **Check against the brief at milestones.** Re-reading the brief before the last round moved effort
   to what is scored: the gaps section, what was rejected, and keeping the code small.
7. **Small and explainable.** I have to explain every line, so simple beat clever. The page went
   from 270 lines to 208 in the last round.
8. **A written handoff between sessions,** holding measured facts and one rule: never fabricate a
   result.

**What the agents got wrong, and what caught it**

| Mistake | Caught by |
|---|---|
| The first duration rule rejected vendor 7's entire feed | Profiling the real data |
| "All days" numbers compared weekend snow with weekday dry weather | Subagent review 1 |
| An ignore rule would have kept the page's data out of git | Subagent review 1 |
| Rate code 99 trips counted in the metered fare, and no test on the fare and tip comparison | Subagent review 2 |
| A time-of-day chart that was mostly greyed out | My own review of the page |
| README claims that did not hold: this section's opening contradicted its own table, and the decisions section ran past half a page | Subagent review 3 |

None of these made the build or the tests fail at the time. That is why the verification steps
exist.
