-- Mart. Grain: one row per pickup borough per hour of the window, INCLUDING hours with no trips.
--
-- The grid is built first (every hour x every borough) and trips are joined onto it. Aggregating
-- the fact alone would have no row for an empty hour, and "average trips per hour" would then
-- silently skip the quietest hours, which are exactly the ones bad weather produces.
--
-- All measures are additive counts and sums, so any roll-up can recompute its ratios correctly.

with hours as (

    select * from {{ ref('dim_weather_hour') }}

),

boroughs as (

    select distinct borough from {{ ref('dim_zone') }}

),

trips as (

    select
        fct_trips.pickup_hour,
        dim_zone.borough,
        count(*) as trip_count,
        count(*) filter (where fct_trips.is_fare_valid) as fare_trip_count,
        sum(fct_trips.fare_amount) filter (where fct_trips.is_fare_valid) as fare_amount_sum,
        count(*) filter (where fct_trips.is_tip_eligible) as tip_trip_count,
        sum(fct_trips.tip_amount) filter (where fct_trips.is_tip_eligible) as tip_amount_sum,
        sum(fct_trips.fare_amount) filter (where fct_trips.is_tip_eligible) as tip_fare_amount_sum
    from {{ ref('fct_trips') }} as fct_trips
    inner join {{ ref('dim_zone') }} as dim_zone
        on dim_zone.location_id = fct_trips.pickup_location_id
    group by fct_trips.pickup_hour, dim_zone.borough

)

select
    hours.weather_hour as pickup_hour,
    boroughs.borough as pickup_borough,

    hours.weather_date as pickup_date,
    hours.hour_of_day,
    hours.time_of_day,
    hours.day_type,
    hours.is_weekend,
    hours.is_holiday,
    hours.weather_condition,
    hours.temperature_band,
    hours.temperature_c,
    hours.precipitation_mm,
    hours.rain_mm,
    hours.snowfall_cm,

    coalesce(trips.trip_count, 0) as trip_count,
    coalesce(trips.fare_trip_count, 0) as fare_trip_count,
    coalesce(trips.fare_amount_sum, 0) as fare_amount_sum,
    coalesce(trips.tip_trip_count, 0) as tip_trip_count,
    coalesce(trips.tip_amount_sum, 0) as tip_amount_sum,
    coalesce(trips.tip_fare_amount_sum, 0) as tip_fare_amount_sum
from hours
cross join boroughs
left join trips
    on trips.pickup_hour = hours.weather_hour
    and trips.borough = boroughs.borough
