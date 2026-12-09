output "lake_bucket" {
  value = aws_s3_bucket.lake.id
}

output "athena_workgroup" {
  value = aws_athena_workgroup.xm.name
}

output "silver_database" {
  value = aws_glue_catalog_database.silver.name
}

output "gold_database" {
  value = aws_glue_catalog_database.gold.name
}

output "state_machine_arn" {
  value = aws_sfn_state_machine.pipeline.arn
}

output "ingest_lambda" {
  value = aws_lambda_function.ingest.function_name
}

output "glue_jobs" {
  value = {
    silver = aws_glue_job.silver.name
    gold   = aws_glue_job.gold.name
  }
}
