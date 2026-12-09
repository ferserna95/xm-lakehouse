# Runbook: desde cero hasta consultas en Athena

## 0. Preparar la cuenta de AWS (una sola vez)

1. Cree una cuenta en <https://aws.amazon.com> y active **MFA** en el usuario root. No use root para trabajar.
2. En **IAM Identity Center** (recomendado) o en IAM, cree un usuario para usted con el permiso `AdministratorAccess` (o, en un entorno compartido, un rol con permisos sobre S3, Glue, Lambda, Step Functions, Scheduler, Athena, IAM, SNS, EventBridge y Budgets).
3. Instale la **AWS CLI v2** y configure credenciales:
   ```bash
   aws configure sso          # si usa Identity Center
   # o bien: aws configure    # con access keys de un usuario IAM
   aws sts get-caller-identity
   ```
4. Instale **Terraform ≥ 1.6** y **Python ≥ 3.11**.
5. Región: el proyecto usa `us-east-1` por defecto (más servicios y menor precio). Si prefiere otra, cámbiela en `terraform.tfvars`.

## 1. Probar localmente

```bash
python -m venv .venv && source .venv/bin/activate
make install
make test
# Descarga real de 2 días a ./data, sin AWS:
python src/ingestion/xm_ingest.py --start 2024-11-01 --end 2024-11-02 --sink ./data
```

Revise un archivo de `./data/bronze/xm/...` para confirmar el formato de la respuesta. Si XM cambió un nombre de campo, este es el momento de verlo.

## 2. Desplegar

```bash
cp infra/terraform.tfvars.example infra/terraform.tfvars
# edite alert_email y, si quiere, la región o el horario
make tf-init
make tf-plan     # revise qué se va a crear
make deploy
```

Si configuró `alert_email`, confirme la suscripción en el correo que envía SNS.

## 3. Carga histórica (backfill)

```bash
make backfill START=2023-01-01 END=2024-12-31
```

Esto (1) descarga a Bronze desde su máquina con la CLI, sin el límite de 15 minutos de Lambda, y (2) inicia Step Functions con `skip_ingest=true` para procesar Silver y Gold en esa ventana. Para periodos de varios años con `Gene/Recurso`, suba temporalmente `glue_number_of_workers` (p. ej. a 5).

Seguimiento: `make status`, o en la consola de Step Functions (cada ejecución muestra el grafo y los logs).

## 4. Consultar

Athena → workgroup `xm-lakehouse-dev` → **Saved queries**. Las consultas de `sql/` ya están publicadas con los nombres de base de datos correctos.

## CI/CD con GitHub Actions y OIDC

Los cambios en `infra/`, `src/`, `config/` o `sql/` se despliegan desde GitHub, sin claves de AWS guardadas:

| Evento | Qué pasa | Rol de AWS |
|---|---|---|
| Pull request | `terraform plan`; el resultado aparece en el resumen del job | `xm-lakehouse-github-plan` (solo lectura) |
| Merge a `main` | Espera aprobación en el ambiente `produccion` y luego `terraform apply` | `xm-lakehouse-github-deploy` |

**Configuración inicial (una sola vez):**

1. Crear el bucket de estado y los roles OIDC desde tu PC:
   ```powershell
   terraform -chdir=infra/bootstrap init
   terraform -chdir=infra/bootstrap apply
   terraform -chdir=infra/bootstrap output
   ```
2. Mover el estado local del stack principal a S3:
   ```powershell
   Copy-Item infra\backend.hcl.example infra\backend.hcl   # poner el bucket de "state_bucket"
   terraform -chdir=infra init -migrate-state "-backend-config=backend.hcl"   # comillas: PowerShell parte los argumentos con punto
   ```
3. En GitHub, **Settings → Environments → New environment** `produccion`, con *Required reviewers* (tú mismo).
4. En **Settings → Secrets and variables → Actions**:
   - *Variables*: `AWS_REGION` = `us-east-1`, `TF_STATE_BUCKET`, `AWS_PLAN_ROLE_ARN`, `AWS_DEPLOY_ROLE_ARN` (salidas del paso 1).
   - *Secrets*: `ALERT_EMAIL` (correo de alertas; si falta, Terraform quitaría la suscripción y el presupuesto).

Con OIDC en marcha ya no necesitas claves de acceso: elimina la de tu usuario IAM y en tu PC usa `aws login`, que entrega credenciales temporales con tu sesión de la consola.

## dbt diario en GitHub Actions

El workflow [`dbt.yml`](../.github/workflows/dbt.yml) ejecuta `dbt build` todos los días a las 9:00 a. m. (hora de Colombia) con el rol `xm-lakehouse-github-dbt`, que solo puede consultar con Athena, leer Silver y Gold y escribir en `xm_lakehouse_dev_dbt` y en `s3://…-lake-…/dbt/`. Publica la documentación de dbt (con el grafo de linaje) en GitHub Pages.

Configuración inicial (una sola vez):
1. `terraform -chdir=infra/bootstrap apply` y copiar la salida `dbt_role_arn`.
2. En GitHub, **Settings → Secrets and variables → Actions → Variables**: crear `AWS_DBT_ROLE_ARN` con ese valor.
3. **Settings → Pages → Source: GitHub Actions**.
4. **Actions → dbt → Run workflow** para la primera ejecución.

## Operación

| Situación | Acción |
|---|---|
| Ejecución diaria fallida | Llega un correo de SNS. Abra la ejecución en Step Functions y siga el enlace a los logs de CloudWatch del paso que falló. Corrija y ejecute `make run-pipeline`. |
| La API de XM estuvo caída varios días | `make backfill START=… END=…` con el rango faltante. |
| Cambió la lógica de Silver | Reprocesar todo: `aws glue start-job-run --job-name xm-lakehouse-dev-silver --arguments '{"--START_DATE":"all","--END_DATE":"all"}'` y luego el job Gold. |
| Agregar una métrica | Añádala a `config/metrics.json`, `make tf-plan deploy` (re-empaqueta la Lambda) y haga backfill sólo de esa métrica: `python src/ingestion/xm_ingest.py --metrics NuevaMetrica --start … --end … --sink s3://…`. |
| Pausar costos | `schedule_enabled = false` y `make tf-plan deploy`. |

### Mantenimiento de Iceberg (mensual)
Cada `MERGE` y cada reconstrucción de Gold crea un snapshot nuevo. Ejecute en Athena, una sentencia a la vez:

```sql
OPTIMIZE xm_lakehouse_dev_silver.hourly REWRITE DATA USING BIN_PACK;
VACUUM xm_lakehouse_dev_silver.hourly;
VACUUM xm_lakehouse_dev_gold.resumen_mensual;
```

`VACUUM` elimina snapshots más antiguos que `vacuum_max_snapshot_age_seconds` (5 días por defecto en Athena) y los archivos huérfanos.

### Problemas frecuentes
- **`AccessDeniedException` en Athena**: su usuario necesita leer `s3://<lake>/silver/*` y `gold/*`; con `AdministratorAccess` no ocurre.
- **El job Silver falla con "no se obtuvo ninguna fila"**: probablemente cambió el formato de respuesta de XM. Compare un archivo reciente de Bronze con `tests/test_transforms.py`.
- **`Payload.start_date` no existe en Step Functions**: la Lambda falló antes de devolver la ventana; revise sus logs en `/aws/lambda/xm-lakehouse-dev-ingest`.

## Destruir el ambiente

```bash
aws s3 rm s3://$(terraform -chdir=infra output -raw lake_bucket) --recursive
# el bucket tiene versionado: vacíe también las versiones desde la consola (botón "Empty")
make destroy
```

## Publicar en GitHub

```bash
make fmt test lint          # el CI exige terraform fmt, ruff y pytest en verde
git init -b main
git add .
git commit -m "Lakehouse XM en AWS: ingesta, Glue/Iceberg, Athena e IaC"
gh repo create xm-lakehouse --public --source . --push     # o cree el repo en github.com y haga git remote add + git push
```

Antes de publicar, confirme que `infra/terraform.tfvars` y el estado de Terraform no están versionados (ya están en `.gitignore`). En GitHub, agregue *topics* (`aws`, `lakehouse`, `iceberg`, `glue`, `athena`, `pyspark`, `terraform`, `energia`, `colombia`) y fije el repo en su perfil.
