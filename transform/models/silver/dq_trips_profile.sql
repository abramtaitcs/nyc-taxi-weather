-- Data-quality findings for the trip data, one row per finding:
--   rejected  rows removed from silver, by rule
--   kept      odd records that stay in silver on purpose (they are still trips)
--   info      evidence for a rule's assumption
-- Print it with: uv run python run.py profile

{%- set kept_checks = {
    'incomplete_record': 'passenger_count is null',
    'flex_fare_trip': 'payment_type = 0',
    'zero_duration': 'dropoff_at = pickup_at',
    'dropoff_before_pickup': 'dropoff_at < pickup_at',
    'duration_over_limit': 'dropoff_at > pickup_at + to_hours(' ~ var('max_trip_hours') ~ ')',
    'zero_passengers': 'passenger_count = 0',
    'zero_distance': 'trip_distance_miles = 0',
    'distance_over_100_miles': 'trip_distance_miles > 100',
    'rate_code_unknown_99': 'rate_code_id = 99',
    'pickup_zone_unknown': 'pickup_location_id in (264, 265)',
    'not_a_card_payment': 'payment_type <> 1',
    'fare_zero': 'fare_amount = 0',
    'fare_over_cap': 'fare_amount > ' ~ var('max_fare_amount'),
    'negative_tip': 'tip_amount < 0',
    'tip_over_cap': 'tip_amount > fare_amount * ' ~ var('max_tip_share_of_fare'),
    'trip_over_3_hours': 'trip_minutes > 180'
} %}

with trips as (

    select * from {{ ref('int_yellow_trips_classified') }}

),

findings as (

    select 'rejected' as outcome, reject_reason as finding, count(*) as trip_rows
    from trips
    where reject_reason is not null
    group by reject_reason

    {% for finding, condition in kept_checks.items() %}
    union all
    select 'kept', '{{ finding }}', count(*)
    from trips
    where reject_reason is null and {{ condition }}
    {% endfor %}

    union all

    -- The negative_amount rule assumes a negative row is a reversal of a trip that is also present
    -- with positive amounts. This counts how many negative rows really have such a twin.
    select 'info', 'negative_amount_rows_with_a_kept_twin', count(*)
    from trips as reversal
    where reversal.reject_reason = 'negative_amount'
      and exists (
          select 1
          from trips as original
          where original.reject_reason is null
            and original.vendor_id = reversal.vendor_id
            and original.pickup_at = reversal.pickup_at
            and original.dropoff_at = reversal.dropoff_at
            and original.pickup_location_id = reversal.pickup_location_id
            and original.dropoff_location_id = reversal.dropoff_location_id
            and original.total_amount = -reversal.total_amount
      )

)

select
    outcome,
    finding,
    trip_rows,
    round(100.0 * trip_rows / (select count(*) from trips), 3) as pct_of_bronze_rows
from findings
order by outcome desc, trip_rows desc
