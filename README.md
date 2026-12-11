# ⚡ XM Lakehouse: mercado eléctrico colombiano en AWS

[![CI](https://github.com/ferserna95/xm-lakehouse/actions/workflows/ci.yml/badge.svg)](https://github.com/ferserna95/xm-lakehouse/actions/workflows/ci.yml)
[![dbt](https://github.com/ferserna95/xm-lakehouse/actions/workflows/dbt.yml/badge.svg)](https://github.com/ferserna95/xm-lakehouse/actions/workflows/dbt.yml)
[![Terraform](https://img.shields.io/badge/IaC-Terraform-7B42BC)](infra)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Dashboard](https://img.shields.io/badge/dashboard-en%20vivo-orange)](https://ferserna95.github.io/xm-lakehouse/)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen)](CONTRIBUTING.md)

> 🇬🇧 **In English:** a serverless lakehouse on AWS built on public data from XM, the operator of Colombia's wholesale electricity market. It ran **daily in production** with history since January 2024 (the daily run is paused since 10 Dec 2026 to stay within AWS's free plan; one Terraform variable turns it back on): Lambda ingestion → S3 **Bronze/Silver/Gold** with **AWS Glue (PySpark)** and **Apache Iceberg**, queried in **Athena**, orchestrated by **Step Functions + EventBridge** with SNS alerts, all in **Terraform** and deployed from **GitHub Actions via OIDC** (no stored keys). The Gold layer is also built in **dbt** (10 models, 19 data tests, including one that checks dbt and Glue return the same numbers). Results are **validated against XM's official figures** (622.0 vs. 622.31 COP/kWh, March 2024). [Live dashboard](https://ferserna95.github.io/xm-lakehouse/) · [dbt docs & lineage](https://ferserna95.github.io/xm-lakehouse/dbt/). The rest of this README is in Spanish.

Lakehouse serverless en AWS con datos públicos del **mercado de energía mayorista de Colombia**, publicados por [XM](https://www.xm.com.co) (operador del sistema y administrador del mercado). El proyecto aplica la arquitectura *medallion* (Bronze → Silver → Gold) con **S3, AWS Glue (PySpark), Apache Iceberg, Glue Data Catalog y Athena**, y toda la infraestructura está declarada en **Terraform**.

> 📊 **Tablero en vivo:** [ferserna95.github.io/xm-lakehouse](https://ferserna95.github.io/xm-lakehouse/), con precio de bolsa, hidrología y generación, con los datos de la última ejecución (la actualización diaria está en pausa desde el 10 de diciembre de 2026).

```mermaid
flowchart LR
    XM["API pública XM<br/>servapibi.xm.com.co"] -->|POST JSON| L["Lambda<br/>ingesta"]
    subgraph S3["Amazon S3 (lakehouse)"]
        B[("Bronze<br/>JSON crudo")]
        S[("Silver<br/>Iceberg")]
        G[("Gold<br/>Iceberg")]
    end
    L --> B
    B -->|Glue PySpark<br/>MERGE| S
    S -->|Glue PySpark<br/>agregaciones| G
    S & G -.-> C["Glue Data Catalog"]
    C --> A["Amazon Athena<br/>SQL"]
    SCH["EventBridge Scheduler<br/>diario 7:15 COT"] --> SF["Step Functions"]
    SF -. orquesta .-> L
    SF -. orquesta .-> S
    SF -. orquesta .-> G
    SF -->|si falla| SNS["SNS → correo"]
```

## Qué responde

| Pregunta | Tabla |
|---|---|
| ¿Cómo evolucionó el precio de bolsa? ¿A qué hora es más caro? | `gold.precio_bolsa_diario`, `silver.hourly` |
| ¿Cuánta energía se demandó y generó cada día? | `gold.balance_diario` |
| ¿Qué tan hidráulica es la matriz y cómo cambia con El Niño? | `gold.generacion_diaria_fuente`, `gold.resumen_mensual` |
| ¿Cuándo bajan los aportes y embalses, sube el precio? | `gold.resumen_mensual` |

## Resultados

El pipeline corrió a diario en AWS en diciembre de 2026, con histórico desde **enero de 2024**. La ejecución diaria está **en pausa desde el 10 de diciembre de 2026** para no salir del plan gratuito de AWS; se reactiva con `schedule_enabled = true` y habilitando el workflow `dbt` en GitHub Actions. Los datos cargados: unos 6.400 archivos en Bronze y millones de filas horarias en Silver.

**Validación contra cifras oficiales.** El precio de bolsa mensual calculado en `gold.resumen_mensual` coincide con lo publicado por XM: **622,0 COP/kWh en marzo de 2024 y 763,7 en abril de 2024**, frente a 622,31 y 763,48 reportados en el balance mensual de XM, citado por La República (diferencias por redondeo y por ponderar con la demanda horaria).

**Lo que muestran los datos** ([análisis completo](docs/analisis.md)):

![Precio, aportes y embalses](docs/img/precio_hidrologia.png)

- En 2025 llegaron **47 % más aportes hídricos** que en 2024, con una demanda casi igual, y el precio de bolsa promedio cayó **64 %** (de 684 a 248 COP/kWh).
- La variable que mejor acompaña al precio es la **participación hidráulica** en la generación (**r = −0,81**). El nivel de los embalses por sí solo explica poco (r = −0,24).
- La generación **solar** pasó del 3,3 % al 8,2 % de la generación entre enero de 2024 y noviembre de 2026.
- La hora más cara del día es siempre la **19:00–20:00**; en 2026 la más barata se movió a media mañana.

![Participación hidráulica vs precio](docs/img/hidraulica_vs_precio.png)

> Cifras de las tablas Gold con la API pública de XM (enero de 2024 a noviembre de 2026, solo meses completos). Los datos de cada gráfica están en [`docs/data/`](docs/data/) y se regeneran con `python analysis/generate_charts.py`.

## Capa Gold en dbt

La capa Gold también está implementada en **dbt** sobre Athena ([`dbt/`](dbt/)): 6 modelos de *staging* (vistas sobre Silver) y 4 *marts* (tablas Iceberg en `xm_lakehouse_dev_dbt`), con **19 tests de datos**:

- Integridad: claves únicas y no nulas, combinaciones únicas por fecha y fuente.
- Reglas de negocio: precio entre 0 y 5.000 COP/kWh, 24 horas por día, participación por fuente que suma 100 %, datos con menos de 5 días de rezago.
- **Validación de la migración:** `assert_migracion_igual_a_glue` compara el resumen mensual de dbt con el que calcula el job de Glue en PySpark, columna por columna, con una tolerancia de 0,01 %.

Resultado de `dbt build`: **29/29 en verde (10 modelos y 19 tests en 46 s)**, incluida la validación contra Glue. Ambas implementaciones producen los mismos números.

dbt se ejecutaba **todos los días a las 9:00 a. m. (hora de Colombia) desde GitHub Actions** (en pausa desde el 10 de diciembre de 2026), con un rol OIDC de mínimo privilegio, y publica la **documentación con el grafo de linaje** en **[ferserna95.github.io/xm-lakehouse/dbt](https://ferserna95.github.io/xm-lakehouse/dbt/)**. Si un modelo o un test falla, el workflow queda en rojo y llega un aviso.

## Datos de origen

API pública de XM, sin autenticación (documentación: [EquipoAnaliticaXM/API_XM](https://github.com/EquipoAnaliticaXM/API_XM)). Las métricas se configuran en [`config/metrics.json`](config/metrics.json):

| MetricId | Cruce | Granularidad | Unidad | Descripción |
|---|---|---|---|---|
| `PrecBolsNaci` | Sistema | horaria | COP/kWh | Precio de bolsa nacional |
| `DemaReal` | Sistema | horaria | kWh | Demanda real del SIN |
| `Gene` | Sistema | horaria | kWh | Generación real total |
| `Gene` | Recurso | horaria | kWh | Generación real por planta |
| `AporEner` | Sistema | diaria | kWh | Aportes hídricos en energía |
| `VoluUtilDiarEner` | Sistema | diaria | kWh | Volumen útil de embalses |
| `ListadoRecursos` | Sistema | listado | n/a | Maestro de plantas (fuente, tipo, agente) |

Para agregar otra métrica basta con añadirla al JSON; el inventario completo se obtiene con `POST https://servapibi.xm.com.co/lists` y el cuerpo `{"MetricId": "ListadoMetricas"}`.

## Capas

| Capa | Formato | Contenido | Cómo se escribe |
|---|---|---|---|
| **Bronze** `s3://…/bronze/xm/` | JSON Lines | Respuesta original de la API + metadatos de ingesta, un archivo por métrica, cruce y día | Sobrescritura idempotente por día |
| **Silver** `xm_…_silver` | Iceberg (Parquet + zstd) | `hourly`, `daily`, `dim_recursos`: series tipadas, en formato largo, deduplicadas, con hora local y UTC y bandera de calidad | `MERGE INTO` (upsert) |
| **Gold** `xm_…_gold` | Iceberg | `precio_bolsa_diario`, `balance_diario`, `generacion_diaria_fuente`, `resumen_mensual` | `CREATE OR REPLACE` en cada ejecución |

Detalle de columnas en [`docs/diccionario_datos.md`](docs/diccionario_datos.md) y decisiones de diseño en [`docs/arquitectura.md`](docs/arquitectura.md).

## Estructura del repositorio

```
├── config/metrics.json          # Métricas de XM a ingerir
├── src/
│   ├── ingestion/xm_ingest.py   # Lambda + CLI de backfill (sólo librería estándar)
│   └── glue/
│       ├── silver_job.py        # Bronze -> Silver (MERGE Iceberg)
│       ├── gold_job.py          # Silver -> Gold
│       └── lib/xm_transforms.py # Transformaciones PySpark puras (probadas en CI)
├── dbt/                         # Capa Gold en SQL: modelos, tests y documentación (dbt + Athena)
├── dashboard/index.html         # Tablero interactivo (GitHub Pages), sin dependencias externas
├── sql/                         # Consultas de Athena (se publican como "saved queries")
├── infra/                       # Terraform: S3, IAM, Lambda, Glue, Step Functions, Athena, alertas
│   └── bootstrap/               # Estado remoto en S3 + roles OIDC para GitHub Actions
├── tests/                       # pytest: ingesta y transformaciones con Spark local
├── analysis/generate_charts.py  # Gráficas y tablas del análisis (consulta Athena)
├── docs/                        # Arquitectura, diccionario de datos, runbook, análisis
└── .github/workflows/           # ci.yml: lint y pruebas · deploy.yml: Terraform con OIDC · dbt.yml: dbt diario + docs
```

## Despliegue paso a paso

> Si es tu primera vez en AWS, sigue la guía completa en [`docs/runbook.md`](docs/runbook.md) (cuenta, usuario IAM, AWS CLI, Terraform y publicación en GitHub).

**Requisitos:** cuenta de AWS, [AWS CLI v2](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) con credenciales configuradas, [Terraform ≥ 1.6](https://developer.hashicorp.com/terraform/install) y Python ≥ 3.11.

**Windows (PowerShell)**

```powershell
# 1. Entorno y prueba local (no requiere AWS)
python -m venv .venv; .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m pytest -q
python src\ingestion\xm_ingest.py --start 2024-11-01 --end 2024-11-02 --sink .\data

# 2. Desplegar (requiere `aws configure`)
Copy-Item infra\terraform.tfvars.example infra\terraform.tfvars   # editar alert_email
terraform -chdir=infra init
terraform -chdir=infra plan -out=tfplan
terraform -chdir=infra apply tfplan

# 3. Carga histórica: Bronze desde tu PC y luego Silver/Gold en AWS
$bucket = terraform -chdir=infra output -raw lake_bucket
$sfn    = terraform -chdir=infra output -raw state_machine_arn
python src\ingestion\xm_ingest.py --start 2024-01-01 --end 2026-12-07 --sink s3://$bucket
Set-Content backfill.json '{"skip_ingest": true, "start_date": "2024-01-01", "end_date": "2026-12-07"}'
aws stepfunctions start-execution --state-machine-arn $sfn --input file://backfill.json
```

**Linux / macOS** (atajos del `Makefile`)

```bash
make install test
cp infra/terraform.tfvars.example infra/terraform.tfvars
make tf-init tf-plan deploy
make backfill START=2024-01-01 END=2026-12-07
```

Luego, en la consola de **Athena**, elija el workgroup `xm-lakehouse-dev` y abra las consultas guardadas (pestaña *Saved queries*), por ejemplo `02_resumen_mensual`.

```sql
SELECT anio, mes_num, ROUND(precio_ponderado_demanda_cop_kwh, 1) AS precio, ROUND(aportes_gwh, 0) AS aportes
FROM xm_lakehouse_dev_gold.resumen_mensual
ORDER BY anio DESC, mes_num DESC
LIMIT 12;
```

## Costos

Todo es serverless y se cobra por uso. Con la configuración por defecto (2 workers G.1X, un pipeline diario de pocos minutos, datos de unos pocos GB) el costo debería ser de **pocos dólares al mes**, dominado por Glue (se cobra por DPU-hora). Athena cobra por datos escaneados, y las tablas Iceberg particionadas y comprimidas mantienen ese escaneo bajo. Terraform crea un **presupuesto con alerta** (`monthly_budget_usd`) y el workgroup de Athena limita cada consulta a 1 GB escaneado. Verifique con la [calculadora de AWS](https://calculator.aws/) antes de ampliar workers o métricas.

Para no incurrir en costos: `schedule_enabled = false` pausa la ejecución diaria; `make destroy` elimina todo (vacíe antes el bucket del lake, que tiene versionado).

## Desarrollo

```bash
make lint      # ruff
make test      # pytest; las pruebas de Spark se omiten si no hay pyspark instalado
make fmt       # terraform fmt
```

El CI de GitHub Actions ejecuta lint, pruebas (incluye PySpark 3.5, la misma versión de Glue 5.0) y `terraform validate` en cada push y pull request.

**Despliegue continuo:** cada pull request muestra el `terraform plan`, y cada merge a `main` aplica los cambios en AWS tras una aprobación manual. GitHub se autentica en AWS con **OIDC** (credenciales temporales por ejecución); no hay claves de acceso guardadas. Detalles en [`docs/runbook.md`](docs/runbook.md#cicd-con-github-actions-y-oidc).

## Próximos pasos

- Más métricas: precio de oferta, restricciones, emisiones, intercambios internacionales.
- Dashboard en Amazon QuickSight o Streamlit sobre las tablas Gold.
- Reglas de calidad con AWS Glue Data Quality (DQDL).
- Lake Formation para permisos por columna si se comparte con otros equipos.

## Licencia y atribución

Código bajo licencia MIT. Los datos pertenecen a **XM S.A. E.S.P.** y se consumen desde su API pública; revise sus términos de uso antes de redistribuirlos.
