# --------------------------------------------------------------------------- #
# Glue Data Catalog: las tablas Iceberg las crean los jobs; aquí sólo las bases
# --------------------------------------------------------------------------- #
resource "aws_glue_catalog_database" "silver" {
  name         = local.silver_db
  description  = "XM - capa Silver: series limpias y tipadas (Iceberg)"
  location_uri = "s3://${aws_s3_bucket.lake.id}/silver"
}

resource "aws_glue_catalog_database" "gold" {
  name         = local.gold_db
  description  = "XM - capa Gold: tablas resumen para análisis (Iceberg)"
  location_uri = "s3://${aws_s3_bucket.lake.id}/gold"
}

locals {
  script_base = "s3://${aws_s3_bucket.lake.id}/${local.scripts_prefix}"

  iceberg_conf = join(" --conf ", [
    "spark.sql.extensions=org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions",
    "spark.sql.catalog.glue_catalog=org.apache.iceberg.spark.SparkCatalog",
    "spark.sql.catalog.glue_catalog.warehouse=s3://${aws_s3_bucket.lake.id}/warehouse/",
    "spark.sql.catalog.glue_catalog.catalog-impl=org.apache.iceberg.aws.glue.GlueCatalog",
    "spark.sql.catalog.glue_catalog.io-impl=org.apache.iceberg.aws.s3.S3FileIO",
    "spark.sql.session.timeZone=UTC",
  ])

  glue_common_args = {
    "--job-language"                     = "python"
    "--datalake-formats"                 = "iceberg"
    "--conf"                             = local.iceberg_conf
    "--extra-py-files"                   = "${local.script_base}/xm_transforms.py"
    "--enable-metrics"                   = "true"
    "--enable-continuous-cloudwatch-log" = "true"
    "--enable-observability-metrics"     = "true"
    "--job-bookmark-option"              = "job-bookmark-disable"
    "--TempDir"                          = "s3://${aws_s3_bucket.lake.id}/tmp/glue/"
    "--SILVER_DB"                        = aws_glue_catalog_database.silver.name
  }
}

resource "aws_glue_job" "silver" {
  name              = "${local.name}-silver"
  role_arn          = aws_iam_role.glue.arn
  glue_version      = "5.0"
  worker_type       = var.glue_worker_type
  number_of_workers = var.glue_number_of_workers
  timeout           = 60
  max_retries       = 0

  command {
    name            = "glueetl"
    python_version  = "3"
    script_location = "${local.script_base}/silver_job.py"
  }

  default_arguments = merge(local.glue_common_args, {
    "--LAKE_BUCKET"   = aws_s3_bucket.lake.id
    "--START_DATE"    = "auto"
    "--END_DATE"      = "auto"
    "--LOOKBACK_DAYS" = tostring(var.lookback_days)
  })

  execution_property {
    max_concurrent_runs = 1 # evita MERGE concurrentes sobre la misma tabla
  }

  depends_on = [aws_s3_object.glue_scripts]
}

resource "aws_glue_job" "gold" {
  name              = "${local.name}-gold"
  role_arn          = aws_iam_role.glue.arn
  glue_version      = "5.0"
  worker_type       = var.glue_worker_type
  number_of_workers = var.glue_number_of_workers
  timeout           = 60
  max_retries       = 0

  command {
    name            = "glueetl"
    python_version  = "3"
    script_location = "${local.script_base}/gold_job.py"
  }

  default_arguments = merge(local.glue_common_args, {
    "--GOLD_DB" = aws_glue_catalog_database.gold.name
  })

  execution_property {
    max_concurrent_runs = 1
  }

  depends_on = [aws_s3_object.glue_scripts]
}
