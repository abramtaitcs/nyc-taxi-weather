{{ config(materialized='view') }}

-- The analytics view: how weather relates to demand, average fare and tip percentage,
-- by pickup borough and hour of day.
--
-- Grain: pickup borough x day type x hour of day x weather condition. Day type is 'weekday' or
-- 'weekend_or_holiday'. There is deliberately no 'all days' row here: most snow fell on weekends
-- while most dry hours are weekdays, so pooling day types would compare weekend snow with weekday
-- sun. The summary view builds its 'all' row from these cells instead.
-- Each row also carries the difference from DRY weather for the same borough, day type and hour.

with hourly as (

    select * from {{ ref('mart_borough_hour') }}

),

cells as (

    select
        pickup_borough,
        day_type,
        hour_of_day,
        time_of_day,                              -- the four-hour block the hour belongs to
        weather_condition,

        count(*) as n_hours,                      -- observed hours behind this cell: the sample size
        cast(sum(trip_count) as bigint) as trip_count,
        cast(sum(fare_trip_count) as bigint) as fare_trip_count,
        cast(sum(tip_trip_count) as bigint) as tip_trip_count,
        sum(fare_amount_sum) as fare_amount_sum,
        sum(tip_amount_sum) as tip_amount_sum,
        sum(tip_fare_amount_sum) as tip_fare_amount_sum,

        sum(trip_count) / count(*) as trips_per_hour,
        cast(sum(fare_amount_sum) as double) / nullif(sum(fare_trip_count), 0) as avg_fare,
        -- Dollar-weighted: all card tips over all card fares, so a few tiny fares cannot swing it.
        cast(sum(tip_amount_sum) as double) / nullif(sum(tip_fare_amount_sum), 0) as tip_pct
    from hourly
    group by pickup_borough, day_type, hour_of_day, time_of_day, weather_condition

)

select
    cells.*,
    -- Thin samples, one flag per measure: too few days with this weather, or too few trips behind
    -- the measure. In an hour-of-day cell each observed hour is on a different day, so n_hours counts days.
    n_hours < {{ var('min_days') }} or trip_count < {{ var('min_trips') }} as is_thin_demand,
    n_hours < {{ var('min_days') }} or fare_trip_count < {{ var('min_trips') }} as is_thin_fare,
    n_hours < {{ var('min_days') }} or tip_trip_count < {{ var('min_trips') }} as is_thin_tip,

    max(trips_per_hour) filter (where weather_condition = 'dry') over same_slot as dry_trips_per_hour,
    max(avg_fare) filter (where weather_condition = 'dry') over same_slot as dry_avg_fare,
    max(tip_pct) filter (where weather_condition = 'dry') over same_slot as dry_tip_pct,

    trips_per_hour / nullif(max(trips_per_hour) filter (where weather_condition = 'dry') over same_slot, 0) - 1
        as demand_change_vs_dry,                  -- 0.10 means 10% more trips per hour than in dry weather
    avg_fare - max(avg_fare) filter (where weather_condition = 'dry') over same_slot
        as avg_fare_change_vs_dry,                -- dollars
    tip_pct - max(tip_pct) filter (where weather_condition = 'dry') over same_slot
        as tip_pct_change_vs_dry                  -- 0.01 means one percentage point
from cells
window same_slot as (partition by pickup_borough, day_type, hour_of_day)
