-- Aportes hídricos y volumen útil de embalses por día (kWh), en columnas.
select
    date_local,
    sum(case when metric_id = 'AporEner' then value end)         as aportes_kwh,
    sum(case when metric_id = 'VoluUtilDiarEner' then value end) as volumen_util_kwh
from {{ source('silver', 'daily') }}
where entity = 'Sistema'
  and dq_flag = 'ok'
  and metric_id in ('AporEner', 'VoluUtilDiarEner')
group by date_local
