-- Cada día cerrado debe tener los 24 precios horarios (el último día puede estar incompleto).
{{ config(severity='warn') }}
select fecha, horas_con_dato
from {{ ref('precio_bolsa_diario') }}
where horas_con_dato <> 24
  and fecha < (select max(fecha) from {{ ref('precio_bolsa_diario') }})
