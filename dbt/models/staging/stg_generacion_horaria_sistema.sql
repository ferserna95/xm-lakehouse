-- Generación real total del sistema por hora (kWh).
select
    date_local,
    hour,
    ts_local,
    value as generacion_kwh
from {{ source('silver', 'hourly') }}
where metric_id = 'Gene'
  and entity = 'Sistema'
  and dq_flag = 'ok'
