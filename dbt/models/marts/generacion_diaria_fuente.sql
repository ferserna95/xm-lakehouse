-- Generación diaria por fuente de energía (agua, gas, carbón, sol...) y su participación.
with por_fuente as (
    select
        g.date_local                                       as fecha,
        coalesce(r.fuente_energia, 'SIN_CLASIFICAR')       as fuente_energia,
        coalesce(r.tipo_generacion, 'SIN_CLASIFICAR')      as tipo_generacion,
        sum(g.generacion_kwh) / 1e6                        as generacion_gwh,
        count(distinct g.codigo_recurso)                   as recursos_activos
    from {{ ref('stg_generacion_horaria_recurso') }} g
    left join {{ ref('stg_recursos') }} r
        on g.codigo_recurso = r.codigo_recurso
    group by 1, 2, 3
)

select
    fecha,
    fuente_energia,
    tipo_generacion,
    generacion_gwh,
    recursos_activos,
    round(100 * generacion_gwh / sum(generacion_gwh) over (partition by fecha), 3) as participacion_pct
from por_fuente
