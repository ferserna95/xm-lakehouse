-- Maestro de plantas con la fuente de energía y el tipo de generación.
select
    codigo_recurso,
    nombre,
    fuente_energia,
    tipo_generacion
from {{ source('silver', 'dim_recursos') }}
