-- Balance diario del sistema: demanda, generación, hidrología y precio (energía en GWh).
with demanda as (
    select date_local, sum(demanda_kwh) / 1e6 as demanda_gwh
    from {{ ref('stg_demanda_horaria') }}
    group by date_local
),

generacion as (
    select date_local, sum(generacion_kwh) / 1e6 as generacion_gwh
    from {{ ref('stg_generacion_horaria_sistema') }}
    group by date_local
),

hidrologia as (
    select date_local, aportes_kwh / 1e6 as aportes_gwh, volumen_util_kwh / 1e6 as volumen_util_gwh
    from {{ ref('stg_hidrologia_diaria') }}
),

fechas as (
    select date_local from demanda
    union
    select date_local from generacion
    union
    select date_local from hidrologia
)

select
    f.date_local                         as fecha,
    d.demanda_gwh,
    g.generacion_gwh,
    h.aportes_gwh,
    h.volumen_util_gwh,
    p.precio_promedio_cop_kwh,
    p.precio_ponderado_demanda_cop_kwh,
    g.generacion_gwh - d.demanda_gwh     as generacion_menos_demanda_gwh
from fechas f
left join demanda d on f.date_local = d.date_local
left join generacion g on f.date_local = g.date_local
left join hidrologia h on f.date_local = h.date_local
left join {{ ref('precio_bolsa_diario') }} p on f.date_local = p.fecha
