-- Silver weather: one row per New York wall-clock hour of the loaded window.
--
-- Two things about the Open-Meteo response are corrected here:
--   1. Time. The API's local timestamps use one fixed UTC offset for the whole response (the offset
--      on the day you ask), so they are not reliable wall-clock time. The loader requests unix
--      seconds instead, and this model converts those instants to America/New_York.
--   2. Alignment. Precipitation, rain and snowfall are totals for the hour BEFORE their timestamp.
--      A trip hour [H, H+1) is therefore described by the row stamped H+1, so those three columns
--      are taken from the next row. Temperature and wind are instantaneous and stay on H.

with responses as (

    -- Bronze holds exactly one response: the one the loader fetched for this window.
    select cast(payload as json) as payload
    from {{ source('bronze', 'weather_hourly_raw') }}

),

stamped as (

    -- The response holds one array per variable; unnesting them side by side gives one row per hour.
    select
        unnest(from_json(payload -> 'hourly' -> 'time', '["BIGINT"]')) as epoch_seconds,
        unnest(from_json(payload -> 'hourly' -> 'temperature_2m', '["DOUBLE"]')) as temperature_c,
        unnest(from_json(payload -> 'hourly' -> 'apparent_temperature', '["DOUBLE"]')) as apparent_temperature_c,
        unnest(from_json(payload -> 'hourly' -> 'precipitation', '["DOUBLE"]')) as precipitation_mm,
        unnest(from_json(payload -> 'hourly' -> 'rain', '["DOUBLE"]')) as rain_mm,
        unnest(from_json(payload -> 'hourly' -> 'snowfall', '["DOUBLE"]')) as snowfall_cm,
        unnest(from_json(payload -> 'hourly' -> 'snow_depth', '["DOUBLE"]')) as snow_depth_m,
        unnest(from_json(payload -> 'hourly' -> 'weather_code', '["DOUBLE"]')) as weather_code,
        unnest(from_json(payload -> 'hourly' -> 'wind_speed_10m', '["DOUBLE"]')) as wind_speed_kmh
    from responses

),

aligned as (

    select
        cast(to_timestamp(this_hour.epoch_seconds) at time zone 'America/New_York' as timestamp) as weather_hour,
        to_timestamp(this_hour.epoch_seconds) as weather_hour_utc,
        this_hour.temperature_c,
        this_hour.apparent_temperature_c,
        this_hour.wind_speed_kmh,
        this_hour.snow_depth_m,
        cast(this_hour.weather_code as integer) as weather_code,
        next_hour.precipitation_mm,
        next_hour.rain_mm,
        next_hour.snowfall_cm
    from stamped as this_hour
    left join stamped as next_hour
        on next_hour.epoch_seconds = this_hour.epoch_seconds + 3600

)

select aligned.*
from aligned
cross join {{ ref('int_load_window') }} as load_window
where aligned.weather_hour >= load_window.window_start
  and aligned.weather_hour < load_window.window_end
