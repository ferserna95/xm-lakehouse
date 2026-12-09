# Arquitectura y decisiones de diseño

## Flujo diario

1. **EventBridge Scheduler** dispara la máquina de estados a las 7:15 a. m. hora de Colombia (`America/Bogota`).
2. **Step Functions** invoca la **Lambda de ingesta**, que descarga los últimos `lookback_days` (7 por defecto) hasta ayer y escribe en Bronze. Devuelve la ventana procesada.
3. Step Functions lanza el **job Glue Silver** con esa ventana (`--START_DATE`, `--END_DATE`) y espera a que termine (`startJobRun.sync`).
4. Luego lanza el **job Glue Gold**, que reconstruye las tablas resumen.
5. Si cualquier paso falla, una regla de EventBridge publica en **SNS** y llega un correo.

## Decisiones

### ¿Por qué Lambda para la ingesta y no Glue?
La ingesta es I/O de red puro, sin procesamiento pesado: unas decenas de llamadas HTTP por día. Lambda arranca en milisegundos y cuesta fracciones de centavo; un job de Glue cobra un mínimo por ejecución y tarda en arrancar. El script usa sólo la librería estándar (más `boto3`, incluido en el runtime), así que no hay capas ni dependencias que empaquetar. Para cargas históricas grandes la misma lógica corre como CLI desde la máquina del desarrollador, sin el límite de 15 minutos de Lambda.

### Bronze inmutable en contenido, idempotente en llave
Cada objeto de Bronze corresponde a `(granularidad, métrica, cruce, fecha)` y contiene la respuesta **sin transformar** de XM dentro de un sobre con metadatos (`ingested_at`, `source_url`, `unit`). Reingerir un día sobrescribe el mismo objeto. Esto tiene tres ventajas:

- **Reliquidaciones**: XM corrige datos de días recientes; reprocesar 7 días hacia atrás las incorpora sin duplicar.
- **Reprocesamiento**: si cambia la lógica de Silver se puede recalcular todo desde Bronze (`--START_DATE all`).
- **Auditoría**: el versionado de S3 conserva las versiones anteriores de cada archivo durante 30 días.

Las rutas usan estilo Hive (`metric_id=…/date=…`) para que sean legibles y filtrables, pero Silver no depende de la inferencia de particiones de Spark: el job lista las llaves con `boto3`, filtra por fecha y lee sólo esos archivos con un **esquema explícito**. En ese esquema, `Values` es un `map<string,string>`, así que si XM agrega o quita campos el job no se rompe.

### Apache Iceberg en Silver y Gold
Iceberg es lo que convierte el data lake en *lakehouse*:

- **`MERGE INTO`** en Silver: upsert por llave natural (`metric_id, entity, code, ts_local`), sin reescribir particiones completas a mano. Sólo actualiza si la ingesta nueva es más reciente.
- **Transacciones ACID**: Athena nunca lee una tabla a medio escribir.
- **Particionamiento oculto** (`months(date_local)`): las consultas filtran por fecha y Athena poda archivos automáticamente sin columnas `year`/`month` artificiales.
- **Time travel**: `FOR TIMESTAMP AS OF` permite comparar Gold antes y después de una reliquidación.
- **Evolución de esquema** sin recrear tablas.

Las tablas las crea el propio job (DDL en `silver_job.py`, `createOrReplace` en `gold_job.py`), y Terraform sólo crea las bases de datos del catálogo. Así el esquema vive junto al código que lo produce. No se necesita un Glue Crawler.

### Gold se reconstruye completo
Las tablas Gold tienen miles de filas, no millones. Reconstruirlas en cada ejecución es más simple y más correcto que mantener lógica incremental (por ejemplo, un promedio mensual cambia cuando llega una reliquidación de un día de ese mes). Iceberg conserva los snapshots previos.

### Tiempo
Colombia no tiene horario de verano (UTC−5 fijo). XM reporta `Hour01…Hour24`, donde `Hour01` es el periodo 00:00–01:00. Silver guarda:

- `hour` 0–23 y `ts_local` (`timestamp` sin zona): la hora de reloj de Colombia, que es como se analiza el mercado.
- `ts_utc` (`timestamp with time zone`): el instante absoluto, para cruzar con otras fuentes.

La sesión de Spark corre en UTC para que no haya conversiones implícitas.

### Calidad de datos
Silver no descarta filas: marca `dq_flag` = `ok`, `null_value` o `negative`. Gold sólo usa filas `ok`. El job falla si encuentra archivos pero no produce filas (señal de un cambio de formato en la API). La consulta `06_calidad_y_frescura.sql` muestra el rezago y las alertas por métrica.

### Seguridad
- Buckets privados, cifrado SSE-S3, `BucketOwnerEnforced`.
- Roles de mínimo privilegio: la Lambda sólo puede `PutObject` en `bronze/*`; Glue lee Bronze y escribe sólo `silver/`, `gold/`, `warehouse/` y `tmp/`; sus permisos del catálogo se limitan a las dos bases de datos.
- No hay secretos: la API de XM es pública.

### Costos
- Workgroup de Athena con límite de 1 GB escaneado por consulta y resultados que expiran a los 30 días.
- Alerta de presupuesto mensual (AWS Budgets).
- `max_concurrent_runs = 1` en los jobs para evitar ejecuciones duplicadas.
- Lambda en ARM64 (Graviton).

## Alternativas consideradas

| Alternativa | Por qué no (por ahora) |
|---|---|
| Glue Crawler sobre Parquet | Agrega costo y una fuente de esquemas inferidos; Iceberg ya registra las tablas. |
| Glue Workflows | Step Functions da reintentos, ramas (backfill) y visualización más claras. |
| Tablas S3 Tables / Iceberg gestionado | Opción válida; se eligió Iceberg sobre S3 estándar por portabilidad y simplicidad de IAM. |
| Delta Lake / Hudi | Iceberg tiene el soporte más completo en Athena (escritura, `MERGE`, `OPTIMIZE`, `VACUUM`). |
| MWAA (Airflow) | Sobredimensionado y con costo fijo para un pipeline diario de tres pasos. |
