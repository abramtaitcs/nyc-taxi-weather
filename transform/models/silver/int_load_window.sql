-- The analysis window is whatever months were loaded.
-- It is derived from the bronze file names, so the loader's --start / --months arguments are the
-- single source of truth and nothing in dbt has to be edited to load a different window.

with files as (

    select distinct _source_file
    from {{ source('bronze', 'yellow_trips') }}

),

months as (

    select cast(strptime(regexp_extract(_source_file, '(\d{4}-\d{2})', 1), '%Y-%m') as date) as month_start
    from files

)

select
    cast(min(month_start) as timestamp) as window_start,                   -- inclusive
    cast(max(month_start) + interval 1 month as timestamp) as window_end   -- exclusive
from months
