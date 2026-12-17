-- Joining trips to zones and hours must neither drop nor multiply trips:
-- the mart's trip total has to equal the number of rows in the fact.

select
    mart.trips as mart_trips,
    fact.trips as fact_trips
from (select sum(trip_count) as trips from {{ ref('mart_borough_hour') }}) as mart
cross join (select count(*) as trips from {{ ref('fct_trips') }}) as fact
where mart.trips <> fact.trips
