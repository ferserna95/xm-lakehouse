-- Precio de bolsa diario: promedio simple, ponderado por demanda y dispersión intradiaria.
with horas as (
    select
        p.date_local,
        p.hour,
        p.precio_cop_kwh,
        d.demanda_kwh
    from {{ ref('stg_precio_bolsa_horario') }} p
    left join {{ ref('stg_demanda_horaria') }} d
        on p.ts_local = d.ts_local
)

select
    date_local                                                       as fecha,
    avg(precio_cop_kwh)                                              as precio_promedio_cop_kwh,
    sum(precio_cop_kwh * demanda_kwh)
        / sum(case when precio_cop_kwh is not null then demanda_kwh end) as precio_ponderado_demanda_cop_kwh,
    min(precio_cop_kwh)                                              as precio_min_cop_kwh,
    max(precio_cop_kwh)                                              as precio_max_cop_kwh,
    stddev_samp(precio_cop_kwh)                                      as precio_desv_cop_kwh,
    count(precio_cop_kwh)                                            as horas_con_dato,
    max_by(hour, precio_cop_kwh)                                     as hora_precio_max
from horas
group by date_local
