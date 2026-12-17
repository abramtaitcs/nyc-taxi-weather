-- Trip fact. Grain: one row per valid trip.
-- Every trip here counts as demand. The two flags say whether a trip may ALSO be used for the
-- fare and tip metrics, so each metric leaves out only the records that would distort it.

with trips as (

    select * from {{ ref('stg_yellow_trips') }}

),

flagged as (

    select
        *,
        -- By definition the fare metric is the METERED fare, so flex-fare trips (payment_type 0) are
        -- left out: they carry no rate code (no meter tariff) and are priced differently. Their share
        -- rises in snow; that shift is a weather effect too, reported separately in the README.
        fare_amount > 0
        and fare_amount <= {{ var('max_fare_amount') }}
        and payment_type is distinct from 0 as is_fare_valid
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
    -- Only trips whose tip is really recorded can say anything about tipping: card payments, but
    -- not rate code 99 (vendor 1 records a zero tip on 99.99% of them), and not a tip above the
    -- max_tip_share_of_fare var (implausible values such as $294.50 on a $3 fare).
    is_fare_valid
    and payment_type = 1
    and rate_code_id is distinct from 99
    and tip_amount >= 0
    and tip_amount <= fare_amount * {{ var('max_tip_share_of_fare') }} as is_tip_eligible
from flagged
