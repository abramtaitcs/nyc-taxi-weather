-- The mart must hold exactly one row per hour and borough, including hours with no trips.
-- Fails if a cell is missing (the zero-demand hours were lost) or repeated (a join fanned out).

with actual as (

    select
        (select count(*) from {{ ref('mart_borough_hour') }}) as mart_rows,
        (select count(*) from (select distinct pickup_hour, pickup_borough from {{ ref('mart_borough_hour') }})) as distinct_cells

),

expected as (

    select
        (select count(*) from {{ ref('dim_weather_hour') }})
        * (select count(distinct borough) from {{ ref('dim_zone') }}) as expected_rows

)

select *
from actual
cross join expected
where mart_rows <> expected_rows
   or distinct_cells <> expected_rows
