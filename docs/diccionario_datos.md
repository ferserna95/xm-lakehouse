# Diccionario de datos

Las bases de datos se llaman `<project>_<environment>_silver` y `<project>_<environment>_gold`. Con los valores por defecto son `xm_lakehouse_dev_silver` y `xm_lakehouse_dev_gold`.

## Bronze: `s3://<lake>/bronze/xm/`

```
bronze/xm/granularity={hourly|daily|lists}/metric_id={Id}/entity={Cruce}/date={YYYY-MM-DD}/data.json
```

Una línea JSON por archivo:

| Campo | Descripción |
|---|---|
| `metric_id`, `entity`, `granularity`, `unit` | Métrica solicitada (de `config/metrics.json`) |
| `date` | Fecha de los datos. En listados es la fecha de la foto |
| `ingested_at` | Momento de la ingesta (UTC, ISO 8601) |
| `source_url` | Endpoint consultado |
| `items` | Elementos `Items` de la respuesta de XM, **sin modificar** |

## Silver

### `hourly`: series horarias en formato largo
Partición: `metric_id`, `months(date_local)`. Llave: `metric_id, entity, code, ts_local`.

| Columna | Tipo | Descripción |
|---|---|---|
| `metric_id` | string | `PrecBolsNaci`, `DemaReal`, `Gene`… |
| `entity` | string | Cruce: `Sistema`, `Recurso`… |
| `code` | string | `Sistema` o código del recurso (p. ej. `GVIO`) |
| `date_local` | date | Fecha operativa en Colombia |
| `hour` | int | 0–23 (`Hour01` de XM = 0) |
| `ts_local` | timestamp | Inicio del periodo, hora de Colombia (sin zona) |
| `ts_utc` | timestamp with time zone | Inicio del periodo en UTC |
| `value` | double | Valor en la unidad de `unit` |
| `unit` | string | `COP/kWh`, `kWh` |
| `ingested_at` | timestamp | Ingesta que originó el valor vigente |
| `dq_flag` | string | `ok`, `null_value`, `negative` |

### `daily`: series diarias
Partición: `metric_id`, `years(date_local)`. Llave: `metric_id, entity, code, date_local`. Columnas: `metric_id, entity, code, date_local, value, unit, ingested_at, dq_flag`.

### `dim_recursos`: maestro de plantas
Foto más reciente de `ListadoRecursos`.

| Columna | Descripción |
|---|---|
| `codigo_recurso` | Código SIC del recurso (llave) |
| `nombre` | Nombre de la planta |
| `tipo_generacion` | Hidráulica, térmica, solar, eólica… |
| `tipo_despacho` | Despachado centralmente o no |
| `clasificacion` | Tipo de recurso (normal, menor, cogenerador…) |
| `codigo_agente` | Agente generador |
| `fuente_energia` | `AGUA`, `GAS`, `CARBON`, `RAD SOLAR`, `VIENTO`… |
| `fecha_inicio_operacion` | Fecha de entrada en operación |
| `estado` | Estado del recurso |
| `fecha_snapshot`, `ingested_at` | Linaje |

## Gold

### `precio_bolsa_diario`
| Columna | Descripción |
|---|---|
| `fecha` | Día |
| `precio_promedio_cop_kwh` | Promedio aritmético de las 24 horas |
| `precio_ponderado_demanda_cop_kwh` | Σ(precio·demanda)/Σ demanda: costo medio de la energía consumida |
| `precio_min_cop_kwh`, `precio_max_cop_kwh`, `precio_desv_cop_kwh` | Dispersión intradiaria |
| `hora_precio_max` | Hora (0–23) del precio máximo |
| `horas_con_dato` | Completitud (24 = día completo) |

### `balance_diario`
`fecha, demanda_gwh, generacion_gwh, aportes_gwh, volumen_util_gwh, precio_promedio_cop_kwh, precio_ponderado_demanda_cop_kwh, generacion_menos_demanda_gwh`.

### `generacion_diaria_fuente`
`fecha, fuente_energia, tipo_generacion, generacion_gwh, recursos_activos, participacion_pct`. Los recursos que no aparecen en el maestro quedan como `SIN_CLASIFICAR`.

### `resumen_mensual`
`anio, mes_num, mes_inicio, precio_promedio_cop_kwh, precio_ponderado_demanda_cop_kwh, precio_max_cop_kwh, demanda_gwh, generacion_gwh, aportes_gwh, volumen_util_fin_mes_gwh, participacion_hidraulica_pct, dias_con_dato`.

> **Nota:** Las sumas de generación por recurso y del sistema pueden diferir ligeramente por la cobertura del maestro y por los recursos menores. Valide los nombres exactos de los campos de `ListadoRecursos` con una respuesta real de la API: Silver normaliza las llaves a minúsculas, así que los cambios de mayúsculas no rompen el job.
