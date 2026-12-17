-- How the change in trips depends on how hard it rains or snows. Not a model: an analysis behind
-- the README's intensity table. Run it with: uv run python run.py intensity
--
-- Same method as rpt_weather_impact_summary: each rain or snow hour is compared with dry weather
-- in the same borough, hour of day and day type.

with wet_hours as (

    select
        *,
        case
            when weather_condition = 'snow' and snowfall_cm < 0.5 then 'snow 1: light, under 0.5 cm an hour'
            when weather_condition = 'snow' and snowfall_cm < 1 then 'snow 2: moderate, 0.5 to 1 cm an hour'
            when weather_condition = 'snow' then 'snow 3: heavy, 1 cm an hour or more'
            when rain_mm < 1 then 'rain 1: light, under 1 mm an hour'
            else 'rain 2: heavy, 1 mm an hour or more'
        end as intensity
    from {{ ref('mart_borough_hour') }}
    where weather_condition <> 'dry'
      and pickup_borough in ('Manhattan', 'Queens', 'Brooklyn', 'Bronx')

),

dry as (

    select pickup_borough, day_type, hour_of_day, trips_per_hour as dry_trips_per_hour
    from {{ ref('rpt_weather_impact') }}
    where weather_condition = 'dry'

)

select
    wet_hours.pickup_borough,
    wet_hours.intensity,
    count(*) as n_hours,
    count(distinct wet_hours.pickup_date) as n_days,
    round(100 * (sum(wet_hours.trip_count) / sum(dry.dry_trips_per_hour) - 1), 1) as pct_change_in_trips_vs_dry
from wet_hours
inner join dry using (pickup_borough, day_type, hour_of_day)
group by all
order by wet_hours.pickup_borough, wet_hours.intensity
