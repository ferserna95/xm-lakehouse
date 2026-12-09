data "archive_file" "ingest" {
  type        = "zip"
  output_path = "${path.module}/.build/ingest.zip"

  source {
    content  = file("${local.repo_root}/src/ingestion/xm_ingest.py")
    filename = "xm_ingest.py"
  }
  source {
    content  = file("${local.repo_root}/config/metrics.json")
    filename = "metrics.json"
  }
}

resource "aws_cloudwatch_log_group" "ingest" {
  name              = "/aws/lambda/${local.name}-ingest"
  retention_in_days = 30
}

resource "aws_lambda_function" "ingest" {
  function_name    = "${local.name}-ingest"
  role             = aws_iam_role.ingest.arn
  runtime          = "python3.12"
  handler          = "xm_ingest.lambda_handler"
  filename         = data.archive_file.ingest.output_path
  source_code_hash = data.archive_file.ingest.output_base64sha256
  timeout          = 900
  memory_size      = 512
  architectures    = ["arm64"]

  environment {
    variables = {
      LAKE_BUCKET   = aws_s3_bucket.lake.id
      LOOKBACK_DAYS = tostring(var.lookback_days)
      LOG_LEVEL     = "INFO"
    }
  }

  depends_on = [aws_cloudwatch_log_group.ingest]
}
