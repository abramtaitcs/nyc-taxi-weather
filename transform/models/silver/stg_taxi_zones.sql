-- Silver zones: one row per TLC location, typed, with the lookup's two placeholder spellings
-- ('Unknown' and 'N/A') folded into a single 'Unknown' borough.

select
    cast(LocationID as integer) as location_id,
    case when Borough in ('Unknown', 'N/A') then 'Unknown' else Borough end as borough,
    coalesce(nullif(Zone, 'N/A'), 'Unknown') as zone_name,
    nullif(service_zone, 'N/A') as service_zone
from {{ source('bronze', 'taxi_zones') }}
