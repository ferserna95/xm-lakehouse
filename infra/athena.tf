resource "aws_athena_workgroup" "xm" {
  name          = local.name
  force_destroy = true

  configuration {
    enforce_workgroup_configuration    = true
    publish_cloudwatch_metrics_enabled = true
    bytes_scanned_cutoff_per_query     = 1073741824 # 1 GB: freno de costos por consulta

    engine_version {
      selected_engine_version = "Athena engine version 3"
    }

    result_configuration {
      output_location = "s3://${aws_s3_bucket.athena.id}/resultados/"
      encryption_configuration {
        encryption_option = "SSE_S3"
      }
    }
  }
}

# Cada archivo de sql/ queda guardado como consulta en la consola de Athena.
# Los marcadores {{silver}} y {{gold}} se reemplazan por las bases de datos reales.
resource "aws_athena_named_query" "queries" {
  for_each = fileset("${local.repo_root}/sql", "*.sql")

  name      = trimsuffix(each.value, ".sql")
  workgroup = aws_athena_workgroup.xm.id
  database  = aws_glue_catalog_database.gold.name
  query = replace(
    replace(file("${local.repo_root}/sql/${each.value}"), "{{silver}}", local.silver_db),
    "{{gold}}", local.gold_db
  )
}
