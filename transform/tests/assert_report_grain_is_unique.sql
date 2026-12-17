-- Each report holds exactly one row per grain. A join or roll-up that fans out would repeat rows.

select 'rpt_weather_impact' as model, pickup_borough, day_type, cast(hour_of_day as varchar) as slot, weather_condition, count(*) as copies
from {{ ref('rpt_weather_impact') }}
group by all
having count(*) > 1

union all

select 'rpt_weather_impact_summary', pickup_borough, day_type, time_of_day, weather_condition, count(*)
from {{ ref('rpt_weather_impact_summary') }}
group by all
having count(*) > 1
