-- Silver trips: one row per valid trip, typed and deduplicated.
-- Odd-but-real records (zero distance, unknown zone, missing passenger count, extreme fares)
-- are still here on purpose: they are trips, so they count as demand. Gold decides, metric by
-- metric, which of them a number may use.

select
    trip_id,
    vendor_id,
    pickup_at,
    dropoff_at,
    trip_minutes,
    passenger_count,
    trip_distance_miles,
    rate_code_id,
    store_and_fwd_flag,
    pickup_location_id,
    dropoff_location_id,
    payment_type,
    fare_amount,
    extra,
    mta_tax,
    tip_amount,
    tolls_amount,
    improvement_surcharge,
    total_amount,
    congestion_surcharge,
    airport_fee,
    cbd_congestion_fee,
    _source_file,
    _loaded_at
from {{ ref('int_yellow_trips_classified') }}
where reject_reason is null
