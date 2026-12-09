-- Precio de bolsa nacional por hora (COP/kWh). Solo filas que pasaron calidad en Silver.
select
    date_local,
    hour,
    ts_local,
    value as precio_cop_kwh
from {{ source('silver', 'hourly') }}
where metric_id = 'PrecBolsNaci'
  and entity = 'Sistema'
  and dq_flag = 'ok'
