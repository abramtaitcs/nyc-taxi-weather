-- The hour grid assumes the loaded months form one unbroken window.
-- A missing month would otherwise look like a month of zero demand instead of an error.

with loaded as (

    select count(distinct regexp_extract(_source_file, '(\d{4}-\d{2})', 1)) as months_loaded
    from {{ source('bronze', 'yellow_trips') }}

)

select
    loaded.months_loaded,
    load_window.window_start,
    load_window.window_end
from loaded
cross join {{ ref('int_load_window') }} as load_window
where loaded.months_loaded <> date_diff('month', load_window.window_start, load_window.window_end)
