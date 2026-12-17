-- Zone dimension. Grain: one row per TLC taxi zone.

select
    location_id,
    zone_name,
    borough,
    service_zone
from {{ ref('stg_taxi_zones') }}
