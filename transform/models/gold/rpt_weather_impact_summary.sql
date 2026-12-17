{{ config(materialized='view') }}

-- The headline numbers: one row per pickup borough x day type x time of day x weather condition.
-- Day type is 'weekday', 'weekend_or_holiday' or 'all'; time of day is a four-hour block
-- ('00-04' ... '20-24') or 'all'. The page's borough bars and the README use time of day 'all';
-- the page's heatmap uses the blocks.
--
-- Weather does not fall evenly across the day or the week. If it snowed mostly at night, or mostly
-- on Sundays, a plain "snow hours vs dry hours" average would mostly compare night with day, or
-- Sunday with Tuesday. So each condition is compared with what DRY weather produces in the SAME
-- hour of day on the SAME day type:
--
--     expected = for each (day type, hour of day) cell, the dry value of that cell times the
--                condition's own volume in it (its hours for demand, its fare trips for the average
--                fare, its card fares for the tip percentage), summed over the cells
--     change   = observed vs expected
--
-- Every 'all' row sums the same cells (over both day types, or over the blocks), so each hour on each
-- day type is still compared with its own dry baseline. For dry weather the change is zero by construction. Cells with no dry
-- baseline are left out of both sides of the comparison.

with cells as (

    select * from {{ ref('rpt_weather_impact') }}

),

days as (

    -- Distinct days behind each condition: the honest sample size, because one storm spans many hours.
    select
        coalesce(day_type, 'all') as day_type,
        coalesce(time_of_day, 'all') as time_of_day,
        weather_condition,
        count(distinct weather_date) as n_days
    from {{ ref('dim_weather_hour') }}
    group by grouping sets (
        (day_type, time_of_day, weather_condition), (time_of_day, weather_condition),
        (day_type, weather_condition), (weather_condition)
    )

),

rolled_up as (

    select
        pickup_borough,
        coalesce(day_type, 'all') as day_type,        -- NULL only on the roll-ups over both day types
        coalesce(time_of_day, 'all') as time_of_day,  -- NULL only on the roll-ups over the whole day
        weather_condition,

        cast(sum(n_hours) as bigint) as n_hours,
        cast(sum(trip_count) as bigint) as trip_count,
        cast(sum(fare_trip_count) as bigint) as fare_trip_count,
        cast(sum(tip_trip_count) as bigint) as tip_trip_count,

        -- demand: trips per hour
        sum(trip_count) filter (where dry_trips_per_hour is not null) as observed_trips,
        sum(n_hours * dry_trips_per_hour) as expected_trips,
        sum(n_hours) filter (where dry_trips_per_hour is not null) as compared_hours,

        -- average fare, weighted by trips with a usable fare
        cast(sum(fare_amount_sum) filter (where dry_avg_fare is not null) as double) as observed_fare_sum,
        sum(fare_trip_count * dry_avg_fare) as expected_fare_sum,
        sum(fare_trip_count) filter (where dry_avg_fare is not null) as compared_fare_trips,

        -- tip percentage, weighted by card fares
        cast(sum(tip_amount_sum) filter (where dry_tip_pct is not null) as double) as observed_tip_sum,
        cast(sum(tip_fare_amount_sum * dry_tip_pct) as double) as expected_tip_sum,
        cast(sum(tip_fare_amount_sum) filter (where dry_tip_pct is not null) as double) as compared_tip_fares
    from cells
    group by grouping sets (
        (pickup_borough, day_type, time_of_day, weather_condition),
        (pickup_borough, time_of_day, weather_condition),
        (pickup_borough, day_type, weather_condition),
        (pickup_borough, weather_condition)
    )

)

select
    rolled_up.pickup_borough,
    rolled_up.day_type,
    rolled_up.time_of_day,
    rolled_up.weather_condition,
    days.n_days,
    rolled_up.n_hours,
    rolled_up.trip_count,
    rolled_up.fare_trip_count,
    rolled_up.tip_trip_count,
    -- Thin samples, one flag per measure: too few days with this weather, or too few trips behind the measure.
    days.n_days < {{ var('min_days') }} or rolled_up.trip_count < {{ var('min_trips') }} as is_thin_demand,
    days.n_days < {{ var('min_days') }} or rolled_up.fare_trip_count < {{ var('min_trips') }} as is_thin_fare,
    days.n_days < {{ var('min_days') }} or rolled_up.tip_trip_count < {{ var('min_trips') }} as is_thin_tip,

    observed_trips / nullif(compared_hours, 0) as trips_per_hour,
    expected_trips / nullif(compared_hours, 0) as expected_trips_per_hour,
    observed_trips / nullif(expected_trips, 0) - 1 as demand_change_vs_dry,           -- -0.20 = 20% fewer trips

    observed_fare_sum / nullif(compared_fare_trips, 0) as avg_fare,
    expected_fare_sum / nullif(compared_fare_trips, 0) as expected_avg_fare,
    (observed_fare_sum - expected_fare_sum) / nullif(compared_fare_trips, 0) as avg_fare_change_vs_dry,   -- dollars

    observed_tip_sum / nullif(compared_tip_fares, 0) as tip_pct,
    expected_tip_sum / nullif(compared_tip_fares, 0) as expected_tip_pct,
    (observed_tip_sum - expected_tip_sum) / nullif(compared_tip_fares, 0) as tip_pct_change_vs_dry        -- 0.01 = one point
from rolled_up
left join days
    on days.day_type = rolled_up.day_type
    and days.time_of_day = rolled_up.time_of_day
    and days.weather_condition = rolled_up.weather_condition
