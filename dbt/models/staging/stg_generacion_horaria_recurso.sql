-- Generación real por planta y hora (kWh).
select
    date_local,
    hour,
    upper(trim(code)) as codigo_recurso,
    value as generacion_kwh
from {{ source('silver', 'hourly') }}
where metric_id = 'Gene'
  and entity = 'Recurso'
  and dq_flag = 'ok'
