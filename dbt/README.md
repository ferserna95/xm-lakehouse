# dbt: capa Gold en SQL

Este proyecto reconstruye la capa Gold con **modelos SQL versionados, tests de calidad y documentación**, ejecutados en Athena sobre las tablas Silver (Iceberg).

```
silver.hourly ─┬─ stg_precio_bolsa_horario ─┬─ precio_bolsa_diario ─┐
               ├─ stg_demanda_horaria ──────┤                      ├─ balance_diario ─┐
               ├─ stg_generacion_horaria_sistema ──────────────────┘                  ├─ resumen_mensual
               └─ stg_generacion_horaria_recurso ─┬─ generacion_diaria_fuente ────────┘
silver.dim_recursos ─ stg_recursos ───────────────┘
silver.daily ─ stg_hidrologia_diaria ─ (balance_diario)
```

- **staging/**: vistas que filtran y renombran Silver (una por métrica).
- **marts/**: tablas Iceberg en la base de datos `xm_lakehouse_dev_dbt`.
- **tests/**: reglas de negocio (participación = 100 %, 24 horas por día, datos al día) y la **validación de la migración** (`assert_migracion_igual_a_glue`), que compara el resumen mensual de dbt con el de Glue/PySpark.

## Ejecutar (Windows / PowerShell)

```powershell
python -m venv .venv-dbt
.\.venv-dbt\Scripts\Activate.ps1
python -m pip install -r requirements-dbt.txt

aws login
aws configure export-credentials --format powershell | Invoke-Expression

cd dbt
dbt deps                       # instala dbt_utils
dbt debug                      # prueba la conexión con Athena
dbt build                      # crea modelos y corre todos los tests
dbt docs generate; dbt docs serve   # documentación y linaje en el navegador
```
