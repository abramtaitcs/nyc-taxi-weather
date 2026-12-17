{{ config(materialized='table') }}

-- Every bronze trip row, typed, keyed and classified exactly once.
-- reject_reason is NULL for a valid trip; otherwise it names the FIRST rule the row breaks.
-- stg_yellow_trips and trips_rejected are the two halves of this table, so no row can vanish.

{%- set raw_columns = [
    'VendorID', 'tpep_pickup_datetime', 'tpep_dropoff_datetime', 'passenger_count', 'trip_distance',
    'RatecodeID', 'store_and_fwd_flag', 'PULocationID', 'DOLocationID', 'payment_type',
    'fare_amount', 'extra', 'mta_tax', 'tip_amount', 'tolls_amount', 'improvement_surcharge',
    'total_amount', 'congestion_surcharge', 'Airport_fee', 'cbd_congestion_fee'
] %}

{%- set money_columns = [
    'fare_amount', 'extra', 'mta_tax', 'tip_amount', 'tolls_amount', 'improvement_surcharge',
    'total_amount', 'congestion_surcharge', 'airport_fee', 'cbd_congestion_fee'
] %}

with source as (

    select * from {{ source('bronze', 'yellow_trips') }}

),

load_window as (

    select window_start, window_end from {{ ref('int_load_window') }}

),

typed as (

    select
        -- The source has no trip identifier, so the key is a hash of every source column.
        -- Two rows with the same key are the same record delivered twice.
        {{ surrogate_key(raw_columns) }} as trip_id,

        cast(VendorID as integer) as vendor_id,
        cast(tpep_pickup_datetime as timestamp) as pickup_at,
        cast(tpep_dropoff_datetime as timestamp) as dropoff_at,
        cast(passenger_count as integer) as passenger_count,
        cast(trip_distance as double) as trip_distance_miles,
        cast(RatecodeID as integer) as rate_code_id,
        store_and_fwd_flag,
        cast(PULocationID as integer) as pickup_location_id,
        cast(DOLocationID as integer) as dropoff_location_id,
        cast(payment_type as integer) as payment_type,
        {%- for column in money_columns %}
        cast({{ column }} as decimal(10, 2)) as {{ column }},
        {%- endfor %}
        _source_file,
        _loaded_at
    from source

),

numbered as (

    select
        *,
        -- A wrong dropoff time does not make a trip less real, and no metric uses duration, so it
        -- blanks the duration instead of rejecting the trip. Vendor 7 sets dropoff equal to pickup on
        -- every trip; 98% of the rows at 23 hours are short vendor 2 rides with normal fares.
        case
            when dropoff_at > pickup_at and dropoff_at <= pickup_at + to_hours({{ var('max_trip_hours') }})
                then date_diff('second', pickup_at, dropoff_at) / 60.0
        end as trip_minutes,
        row_number() over (partition by trip_id order by _source_file) as copy_number
    from typed

)

select
    numbered.*,
    case
        when copy_number > 1
            then 'duplicate'
        when pickup_at is null or pickup_at < window_start or pickup_at >= window_end
            then 'pickup_outside_window'
        when fare_amount < 0 or total_amount < 0
            then 'negative_amount'
    end as reject_reason
from numbered
cross join load_window
