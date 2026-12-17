-- Trip fact. Grain: one row per valid trip.
-- Every trip here counts as demand. The two flags say whether a trip may ALSO be used for the
-- fare and tip metrics, so each metric leaves out only the records that would distort it.

with trips as (

    select * from {{ ref('stg_yellow_trips') }}

),

flagged as (

    select
        *,
        -- The fare metric is the METERED fare: trips with a meter tariff (rate codes 1 to 6). That
        -- leaves out flex fares (no rate code at all) and rate code 99 (almost all vendor 1, about $4 a
        -- mile with no surcharges, and most common in Brooklyn and the Bronx): both are priced differently.
        fare_amount > 0
        and fare_amount <= {{ var('max_fare_amount') }}
        and coalesce(rate_code_id, 0) between 1 and 6 as is_fare_valid  -- flex fares have no rate code: NULL becomes false
    from trips

)

select
    trip_id,
    pickup_at,
    dropoff_at,
    date_trunc('hour', pickup_at) as pickup_hour,     -- joins to dim_weather_hour.weather_hour
    pickup_location_id,                               -- joins to dim_zone.location_id
    dropoff_location_id,                              -- joins to dim_zone.location_id
    vendor_id,
    payment_type,
    rate_code_id,
    passenger_count,
    trip_distance_miles,
    trip_minutes,
    fare_amount,
    tip_amount,
    total_amount,
    is_fare_valid,
    -- Only trips whose tip is really recorded can say anything about tipping: metered card payments
    -- (cash tips are never recorded), with a tip between zero and max_tip_share_of_fare of the fare
    -- (above it are implausible values such as $294.50 on a $3 fare).
    is_fare_valid
    and payment_type = 1
    and tip_amount between 0 and fare_amount * {{ var('max_tip_share_of_fare') }} as is_tip_eligible
from flagged
