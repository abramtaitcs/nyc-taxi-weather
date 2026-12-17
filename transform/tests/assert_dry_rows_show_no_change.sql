-- Dry weather compared with itself must show no change, for every measure and every report row.
-- Fails if the expected side of the comparison (dry weather in the same hours) is weighted wrongly.

select pickup_borough, day_type, time_of_day, demand_change_vs_dry, avg_fare_change_vs_dry, tip_pct_change_vs_dry
from {{ ref('rpt_weather_impact_summary') }}
where weather_condition = 'dry'
  and (abs(demand_change_vs_dry) > 1e-9 or abs(avg_fare_change_vs_dry) > 1e-9 or abs(tip_pct_change_vs_dry) > 1e-9)
