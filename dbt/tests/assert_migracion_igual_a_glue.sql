-- Validación de la migración: el resumen mensual de dbt debe coincidir con el que
-- calcula el job de Glue en PySpark (tolerancia de 0,01 % por redondeo de punto flotante).
{% set columnas = [
    'precio_promedio_cop_kwh', 'precio_ponderado_demanda_cop_kwh', 'precio_max_cop_kwh',
    'demanda_gwh', 'generacion_gwh', 'aportes_gwh', 'volumen_util_fin_mes_gwh',
    'participacion_hidraulica_pct', 'dias_con_dato'
] %}

select
    coalesce(d.anio, g.anio)       as anio,
    coalesce(d.mes_num, g.mes_num) as mes_num
    {% for c in columnas %}
    , d.{{ c }} as dbt_{{ c }}, g.{{ c }} as glue_{{ c }}
    {% endfor %}
from {{ ref('resumen_mensual') }} d
full outer join {{ source('glue_gold', 'resumen_mensual') }} g
    on d.anio = g.anio and d.mes_num = g.mes_num
where d.anio is null
   or g.anio is null
   {% for c in columnas %}
   or abs(coalesce(cast(d.{{ c }} as double), 0) - coalesce(cast(g.{{ c }} as double), 0))
        > 0.0001 * greatest(abs(coalesce(cast(g.{{ c }} as double), 0)), 1)
   {% endfor %}
