-- Resumen mensual del mercado: precio, energía, hidrología y peso de la generación hidráulica.
with precio_mes as (
    select
        date_trunc('month', p.date_local)                                  as mes,
        avg(p.precio_cop_kwh)                                              as precio_promedio_cop_kwh,
        sum(p.precio_cop_kwh * d.demanda_kwh)
            / sum(case when p.precio_cop_kwh is not null then d.demanda_kwh end) as precio_ponderado_demanda_cop_kwh,
        max(p.precio_cop_kwh)                                              as precio_max_cop_kwh
    from {{ ref('stg_precio_bolsa_horario') }} p
    left join {{ ref('stg_demanda_horaria') }} d
        on p.ts_local = d.ts_local
    group by 1
),

balance_mes as (
    select
        date_trunc('month', fecha)                                         as mes,
        sum(demanda_gwh)                                                   as demanda_gwh,
        sum(generacion_gwh)                                                as generacion_gwh,
        sum(aportes_gwh)                                                   as aportes_gwh,
        max_by(volumen_util_gwh, case when volumen_util_gwh is not null then fecha end) as volumen_util_fin_mes_gwh,
        count(distinct fecha)                                              as dias_con_dato
    from {{ ref('balance_diario') }}
    group by 1
),

hidraulica_mes as (
    select
        date_trunc('month', fecha)                                         as mes,
        100 * sum(case when fuente_energia = 'AGUA' then generacion_gwh else 0 end)
            / sum(generacion_gwh)                                          as participacion_hidraulica_pct
    from {{ ref('generacion_diaria_fuente') }}
    group by 1
),

meses as (
    select mes from precio_mes
    union
    select mes from balance_mes
)

select
    year(m.mes)                            as anio,
    month(m.mes)                           as mes_num,
    m.mes                                  as mes_inicio,
    p.precio_promedio_cop_kwh,
    p.precio_ponderado_demanda_cop_kwh,
    p.precio_max_cop_kwh,
    b.demanda_gwh,
    b.generacion_gwh,
    b.aportes_gwh,
    b.volumen_util_fin_mes_gwh,
    h.participacion_hidraulica_pct,
    b.dias_con_dato
from meses m
left join precio_mes p on m.mes = p.mes
left join balance_mes b on m.mes = b.mes
left join hidraulica_mes h on m.mes = h.mes
