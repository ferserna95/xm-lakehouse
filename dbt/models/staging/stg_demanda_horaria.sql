-- Demanda real del SIN por hora (kWh).
select
    date_local,
    hour,
    ts_local,
    value as demanda_kwh
from {{ source('silver', 'hourly') }}
where metric_id = 'DemaReal'
  and entity = 'Sistema'
  and dq_flag = 'ok'
