-- Every bronze trip row must end up in exactly one place: silver, or the rejected set.
-- Fails if classification ever drops or multiplies rows (for example a bad join to the load window).

with counts as (

    select
        (select count(*) from {{ source('bronze', 'yellow_trips') }}) as bronze_rows,
        (select count(*) from {{ ref('stg_yellow_trips') }}) as silver_rows,
        (select count(*) from {{ ref('trips_rejected') }}) as rejected_rows

)

select *
from counts
where bronze_rows <> silver_rows + rejected_rows
