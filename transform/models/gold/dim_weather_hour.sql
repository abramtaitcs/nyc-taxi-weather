-- Hour dimension. Grain: one row per New York wall-clock hour of the loaded window.
-- Carries the weather for that hour and the calendar attributes used to compare like with like.
-- It doubles as the hour spine for the mart: it has every hour, whether or not a trip happened.

with weather as (

    select * from {{ ref('stg_weather_hourly') }}

),

holidays as (

    select holiday_date from {{ ref('us_federal_holidays') }}

),

calendar as (

    select
        weather.*,
        cast(weather.weather_hour as date) as weather_date,
        hour(weather.weather_hour) as hour_of_day,
        dayname(weather.weather_hour) as day_name,
        isodow(weather.weather_hour) in (6, 7) as is_weekend,
        holidays.holiday_date is not null as is_holiday
    from weather
    left join holidays
        on holidays.holiday_date = cast(weather.weather_hour as date)

)

select
    weather_hour,
    weather_hour_utc,
    weather_date,
    hour_of_day,
    -- Four-hour block of the day ('00-04' ... '20-24'). Rain and snow cover too few hours for a
    -- reliable number per single hour of day, so the time-of-day views work in these blocks.
    lpad(cast(hour_of_day // 4 * 4 as varchar), 2, '0') || '-' || lpad(cast(hour_of_day // 4 * 4 + 4 as varchar), 2, '0') as time_of_day,
    day_name,
    is_weekend,
    is_holiday,
    case when is_weekend or is_holiday then 'weekend_or_holiday' else 'weekday' end as day_type,

    temperature_c,
    apparent_temperature_c,
    precipitation_mm,
    rain_mm,
    snowfall_cm,
    snow_depth_m,
    wind_speed_kmh,
    weather_code,

    -- What it was doing during the hour. Snow wins over rain when both fell.
    case
        when snowfall_cm >= {{ var('snow_cm_per_hour') }} then 'snow'
        when rain_mm >= {{ var('rain_mm_per_hour') }} then 'rain'
        else 'dry'
    end as weather_condition,

    case
        when temperature_c < 0 then 'freezing'
        when temperature_c < 10 then 'cold'
        else 'mild'
    end as temperature_band
from calendar
