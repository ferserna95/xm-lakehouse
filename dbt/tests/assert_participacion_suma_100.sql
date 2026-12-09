-- La participación de todas las fuentes debe sumar 100 % cada día.
select fecha, sum(participacion_pct) as total
from {{ ref('generacion_diaria_fuente') }}
group by fecha
having abs(sum(participacion_pct) - 100) > 0.1
