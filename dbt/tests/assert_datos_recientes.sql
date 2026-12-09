-- XM publica con unos 2 días de rezago: si el último dato tiene más de 5 días, la ingesta está fallando.
select max(fecha) as ultima_fecha
from {{ ref('precio_bolsa_diario') }}
having max(fecha) < current_date - interval '5' day
