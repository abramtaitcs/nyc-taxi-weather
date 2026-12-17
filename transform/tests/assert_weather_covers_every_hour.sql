-- Exactly one weather row for every hour of the window, with the measurements the report needs.
-- Returns the hours that are missing or incomplete.
--
-- It also fails, on purpose, for a window that contains a daylight-saving change: the spring hour
-- that does not exist has no weather row. Trip timestamps carry no time zone, so that day cannot
-- be aligned safely; see "Known gaps" in the README.

with expected as (

    select unnest(generate_series(window_start, window_end - interval 1 hour, interval 1 hour)) as weather_hour
    from {{ ref('int_load_window') }}

)

select expected.weather_hour
from expected
left join {{ ref('dim_weather_hour') }} as actual
    on actual.weather_hour = expected.weather_hour
where actual.weather_hour is null
   or actual.temperature_c is null
   or actual.rain_mm is null
   or actual.snowfall_cm is null
