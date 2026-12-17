# NYC taxis and weather

A small end-to-end pipeline on public NYC data. A Python loader pulls three months of yellow taxi
trips, the taxi zone lookup and hourly weather into DuckDB. dbt models them in bronze, silver and
gold layers. A one-page Streamlit view answers: **how does weather affect taxi demand, average fare
and tip percentage, by pickup borough and hour of day?**

**Analytics page: https://nyc-taxi-weather-abram.streamlit.app/** (on Streamlit's free tier an idle
app sleeps; the first visit may show a short wake-up screen).

The page has a filter bar (rain or snow, measure, day type, hours of day, boroughs, thin samples)
and three views:

1. **Which boroughs feel it.** The change vs dry weather by borough.
2. **When in the day.** The same change as a borough × time-of-day heatmap, in four-hour blocks:
   rain and snow cover too few hours for a reliable number per single hour.
3. **Borough close-up.** Headline cards and an hour-by-hour profile of dry vs the chosen weather.

Weather colours: orange dry, blue rain, green snow. Changes: green for higher than dry, red for lower,
always printed with a sign.

## Quick start

Prerequisites: [git](https://git-scm.com/) and [uv](https://docs.astral.sh/uv/). Each command
below works unchanged in bash, zsh, PowerShell and cmd.exe, which is why there is a Python task
runner (`run.py`) and no Makefile.

```bash
git clone https://github.com/abramtaitcs/nyc-taxi-weather.git
cd nyc-taxi-weather
uv sync --frozen
uv run python run.py all
uv run python run.py dashboard
```

1. `uv sync --frozen` creates the Python 3.11 to 3.13 environment from the lockfile.
2. `run.py all` downloads about 197 MB, loads bronze, then runs `dbt build` (models and tests) and
   the publish step. After the download it takes well under a minute, and a second run downloads
   nothing.
3. `run.py dashboard` opens the page locally.

Other tasks: `run.py profile` prints the data-quality findings; `run.py smoke` runs the offline
end-to-end test on synthetic data (about 10 seconds); `run.py docs` builds the dbt docs site with
lineage. `uv run python run.py --help` lists every task.

## How it works

```
TLC trip files (Parquet) ─┐
Zone lookup (CSV) ────────┼─ el/load.py ─> data/landing/ ─> bronze.* (DuckDB, raw as loaded)
Open-Meteo (JSON) ────────┘                                    │  dbt
   silver: int_load_window, int_yellow_trips_classified ─> stg_yellow_trips + trips_rejected,
           dq_trips_profile, stg_taxi_zones, stg_weather_hourly
   gold:   dim_zone, dim_weather_hour, fct_trips ─> mart_borough_hour
           ─> rpt_weather_impact ─> rpt_weather_impact_summary
                                                               │
   el/publish.py ─> app/data/*.parquet (about 80 KB) ─> app/dashboard.py (Streamlit)
```

| Model | Layer | Grain | Key |
|---|---|---|---|
| `bronze.*` | bronze | as delivered, plus source file and load time; declared as dbt sources | none |
| `int_yellow_trips_classified` | silver | one row per bronze trip row, with `reject_reason` (NULL means valid) | none |
| `stg_yellow_trips` / `trips_rejected` | silver | the valid and rejected halves of the table above | `trip_id` / none |
| `stg_weather_hourly` | silver | one row per New York hour of the window | `weather_hour` |
| `dim_zone`, `dim_weather_hour` | gold | one row per zone; one row per hour (weather + calendar) | `location_id`, `weather_hour` |
| `fct_trips` | gold | one row per valid trip, with `is_fare_valid` and `is_tip_eligible` | `trip_id` |
| `mart_borough_hour` | gold | pickup borough x hour, including hours with no trips | both |
| `rpt_weather_impact` | gold | borough x day type x hour of day x weather condition | those four |
| `rpt_weather_impact_summary` | gold | borough x day type (or all) x four-hour block (or all) x weather condition | those four |

`trip_id` is an md5 of all 20 source columns, because the source has no trip identifier. The
loader's `--start` and `--months` set the window: bronze loads only those months, and dbt derives
the window from the loaded file names.

## What the data contained

11,429,761 rows loaded. 116,206 (1.02%) are rejected to `trips_rejected` with a reason, and none is
deleted. 11,313,555 valid trips remain. The rule is: reject a row only if it is not a separate trip
inside the window. Keep everything else, and leave a field out of the metric it would distort.

| Finding | Rows | Handling |
|---|---|---|
| Negative amounts (reversal rows: disputes, no-charge, cash) | 116,193 | Rejected. 89.5% exactly mirror a kept trip, which stays. |
| Pickup outside the window; exact duplicates | 13; 0 | Rejected. |
| Wrong dropoff time: equal to pickup, which is every one of vendor 7's 142,362 trips | 143,683 | Kept, with `trip_minutes` NULL. Distances and fares are normal. |
| Wrong dropoff time: over 12 hours (1,331 of them at 23 hours, 98% short vendor 2 rides) or before pickup | 2,750; 4 | Kept, with `trip_minutes` NULL. No metric uses duration. |
| Flex-fare trips (`payment_type` 0): exactly the 28.9% of rows with five null fields | 3,306,764 | Kept for demand. Not in the average *metered* fare: no rate code, and $26.79 on average against $20.11 for card. |
| Card trips with rate code 99 (99.9% vendor 1; 25% of Brooklyn and 46% of Bronx trips) | 328,634 | Kept. Not in tips: 99.99% record a tip of zero. |
| Tip larger than the fare (for example $294.50 on a $3.00 fare) | 13,370 | Kept. Not in tips. |
| Fare zero or above $500 | 5,168; 173 | Kept. Not in fare or tips. |
| Zero distance, zero passengers, unknown pickup zone | 392,890; 46,412; 18,198 | Kept. Still trips, so still demand. |

Several rules changed after the first real run, because the data contradicted the first version:

- **Wrong dropoff times.** The first duration rule rejected vendor 7's whole feed. A dbt test now
  fails if any vendor loses more than 10% of its rows.
- **Rate code 99.** Including these trips put Bronx tips at 0.3% and Brooklyn's at 2.5% (11.0% and
  17.7% without them).
- **Flex fares.** Leaving them out of the fare metric is a definition, not a data fix. Flex fares
  rise from 28.9% to 40.2% of trips in snow, and the card share falls from 61.5% to 50.9%, a weather
  effect in its own right. With flex fares included, the Manhattan snow fare change is +$0.40; without
  them it is −$0.53.

(`run.py profile` counts rate code 99 across all payment types: 328,780.)

## The answer

Each weather condition is compared with dry weather in the same borough, day type and hour of day,
then the two day types are added up (`rpt_weather_impact_summary`, day type `all`). This matters:
82 of the 115 snow hours fell on weekends or holidays, against 30% of dry hours.

| Pickup borough | Trips per hour: rain | Trips per hour: snow | Metered fare: snow | Tip %: snow |
|---|---|---|---|---|
| Manhattan (86% of trips) | +6.8% | −31.9% | −$0.53 | +0.4 pts |
| Queens (9%) | +3.2% | −31.1% | +$0.21 | −0.5 pts |
| Brooklyn (4%) | −5.5% | −16.6% | +$0.19 | +0.1 pts |
| Bronx (1%) | −4.9% | −8.0% | −$1.42 | too few card trips (69) |

- **Rain adds trips in Manhattan:** +11.3% on weekdays, mostly from late morning to evening
  (+10% to +21% an hour, highest at 15:00).
- **Snow removes about a third of trips in Manhattan and Queens.** Weekday snow in Manhattan reads
  −51.5%, but that figure rests on 7 days. Two drive it: 23 February, the second day of the
  blizzard (15 of the 33 hours, −89%), and 26 December, the day after Christmas. On the other days the change
  is between −16% and +12%.
- **Fares and tips barely move.** Fares change by about a dollar or less and tips by under a
  point, wherever the sample is large.
- **Limits.** Rain comes from 17 days and snow from 19. A storm cuts the supply of cabs as well as
  demand. Staten Island and EWR average under one pickup an hour, so their numbers are noise.

## Decisions and known gaps

**Choices.**
- **Extract and load:** plain Python (`requests` + DuckDB). Three files and one API call do not
  need dlt or Airbyte.
- **Landing:** a folder (a stand-in for object storage) with a manifest of each file's checksum and
  Last-Modified header, so bronze can rebuild without downloading again.
- **Engine:** DuckDB needs no server or credentials.
- **dbt Core 1.12, not v2:** v2 ships outside the lockfile, and its DuckDB adapter is still catching
  up. The project does parse under v2 (`run.py v2-check`).
- **Page:** Streamlit reads a small gold extract.
- **Orchestration:** none; `run.py` only chains commands.
- **Window:** December 2025 to February 2026, with no clock change and one schema.

**Scale.**
- **At 10x:** DuckDB still copes once `fct_trips` is incremental by month. Today the warehouse holds
  three full copies of the trips (1.6 GB from 197 MB of Parquet).
- **At 100x:** Parquet or Iceberg in object storage, a warehouse engine, incremental models, and an
  orchestrator for backfills. Reload a whole source month instead of merging on `trip_id`, which is
  a hash of the row's contents.

**Gaps.**
- **Operations:** no schedule, alerting, environments or access control.
- **Re-published files:** not detected, although the manifest holds the checksums to do it.
- **Clock changes:** not supported (a test fails on purpose).
- **Weather:** one modelled grid point, which understates storms (19.1 cm modelled against about
  29 cm measured on 25 January).
- **Scope:** yellow cabs only, and no uncertainty measure.
- **First next step:** scheduled monthly incremental loads with freshness, volume and reject-rate
  alerts.

## Tests

- **`dbt build`** runs 50 data tests and 2 unit tests: keys, relationships, accepted values, and
  singular tests. The singular tests check that:
  - bronze rows equal classified rows;
  - no vendor loses over 10% to rejects;
  - the months are contiguous;
  - every hour has weather;
  - the mart grid is complete and sums to the fact.

  `dbt source freshness` warns when nothing has been fetched for 35 days.
- **`run.py smoke`** serves synthetic sources from a local web server. It plants every kind of bad
  record, a known weather effect and a day-type effect (weekends twice as busy, most snow on
  Sundays). It runs the real loader twice, then `dbt build` and the publish step, and asserts every
  count to the row and every metric to the decimal, overall, per day type and per four-hour block.
  Checked by mutation: removing the flex-fare
  rule, the rate code 99 rule, the day-type comparison or the holiday calendar makes it fail.
- **CI** (`.github/workflows/ci.yml`) runs the smoke test, the v2 parse, and a headless check of the
  page on the committed extract, on Ubuntu and Windows.
- **Not caught:**
  - plausible but wrong values;
  - a re-published file;
  - weather-model error;
  - selection effects;
  - a new quirk in a vendor's feed. Vendor 7's was found by profiling, not by a test.

## How agents were used

- **The owner** set the scope, asked for an analysis and a plan before any build, and approved it.
  They commissioned an independent agent review of the finished code and directed which findings
  to fix.
- **The agent (Claude Code)** proposed the stack, window, rules and metric definitions, and wrote
  the code over several sessions. It verified claims against the sources instead of assuming them:
  Parquet footers, link checks, the weather API's time-offset behaviour. It tested everything on
  synthetic data with planted defects first. On real data it profiled, found and fixed the rule
  problems above, and planted each case in the smoke test.
- **A second agent** reviewed everything from scratch. It found:
  - the day-type confound in the "all days" numbers;
  - an ignore rule that would have kept the page's data out of git;
  - the freshness check measuring the wrong thing;
  - the loader window depending on the landing folder.

  All four are fixed.
