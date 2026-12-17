{{ config(materialized='view') }}

-- One row of context for the page: the loaded window, how many trips were kept and rejected, and the
-- thresholds behind the weather conditions and thin-sample flags, so the page never restates a dbt var.

select
    load_window.window_start,
    load_window.window_end,
    (select count(*) from {{ ref('fct_trips') }}) as valid_trips,
    (select count(*) from {{ ref('trips_rejected') }}) as rejected_records,
    (select max(_loaded_at) from {{ source('bronze', 'yellow_trips') }}) as loaded_at,
    {{ var('rain_mm_per_hour') }} as rain_mm_per_hour,
    {{ var('snow_cm_per_hour') }} as snow_cm_per_hour,
    {{ var('min_days') }} as min_days,
    {{ var('min_trips') }} as min_trips
from {{ ref('int_load_window') }} as load_window
