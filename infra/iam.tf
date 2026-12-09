data "aws_iam_policy_document" "assume" {
  for_each = {
    glue      = "glue.amazonaws.com"
    lambda    = "lambda.amazonaws.com"
    states    = "states.amazonaws.com"
    scheduler = "scheduler.amazonaws.com"
  }
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = [each.value]
    }
  }
}

# --------------------------------------------------------------------------- #
# Lambda de ingesta: sólo escribe en bronze/
# --------------------------------------------------------------------------- #
resource "aws_iam_role" "ingest" {
  name               = "${local.name}-ingest"
  assume_role_policy = data.aws_iam_policy_document.assume["lambda"].json
}

resource "aws_iam_role_policy_attachment" "ingest_logs" {
  role       = aws_iam_role.ingest.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "ingest" {
  role = aws_iam_role.ingest.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["s3:PutObject"]
      Resource = "${aws_s3_bucket.lake.arn}/bronze/*"
    }]
  })
}

# --------------------------------------------------------------------------- #
# Glue: lee bronze/, escribe silver/ y gold/, administra el catálogo
# --------------------------------------------------------------------------- #
resource "aws_iam_role" "glue" {
  name               = "${local.name}-glue"
  assume_role_policy = data.aws_iam_policy_document.assume["glue"].json
}

resource "aws_iam_role_policy_attachment" "glue_service" {
  role       = aws_iam_role.glue.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSGlueServiceRole"
}

resource "aws_iam_role_policy" "glue" {
  role = aws_iam_role.glue.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ListLake"
        Effect   = "Allow"
        Action   = ["s3:ListBucket", "s3:GetBucketLocation"]
        Resource = aws_s3_bucket.lake.arn
      },
      {
        Sid    = "ReadBronzeAndScripts"
        Effect = "Allow"
        Action = ["s3:GetObject"]
        Resource = [
          "${aws_s3_bucket.lake.arn}/bronze/*",
          "${aws_s3_bucket.lake.arn}/${local.scripts_prefix}/*",
        ]
      },
      {
        Sid    = "ReadWriteCuratedLayers"
        Effect = "Allow"
        Action = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = [
          "${aws_s3_bucket.lake.arn}/silver/*",
          "${aws_s3_bucket.lake.arn}/gold/*",
          "${aws_s3_bucket.lake.arn}/warehouse/*",
          "${aws_s3_bucket.lake.arn}/tmp/*",
        ]
      },
      {
        Sid    = "GlueCatalog"
        Effect = "Allow"
        Action = [
          "glue:GetDatabase", "glue:GetDatabases",
          "glue:GetTable", "glue:GetTables", "glue:CreateTable", "glue:UpdateTable", "glue:DeleteTable",
          "glue:GetPartition", "glue:GetPartitions", "glue:BatchGetPartition",
        ]
        Resource = [
          "arn:aws:glue:${var.region}:${local.account_id}:catalog",
          aws_glue_catalog_database.silver.arn,
          aws_glue_catalog_database.gold.arn,
          "arn:aws:glue:${var.region}:${local.account_id}:table/${local.silver_db}/*",
          "arn:aws:glue:${var.region}:${local.account_id}:table/${local.gold_db}/*",
        ]
      },
    ]
  })
}

# --------------------------------------------------------------------------- #
# Step Functions: invoca la Lambda y los jobs de Glue
# --------------------------------------------------------------------------- #
resource "aws_iam_role" "states" {
  name               = "${local.name}-pipeline"
  assume_role_policy = data.aws_iam_policy_document.assume["states"].json
}

resource "aws_iam_role_policy" "states" {
  role = aws_iam_role.states.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["lambda:InvokeFunction"]
        Resource = [aws_lambda_function.ingest.arn, "${aws_lambda_function.ingest.arn}:*"]
      },
      {
        Effect   = "Allow"
        Action   = ["glue:StartJobRun", "glue:GetJobRun", "glue:GetJobRuns", "glue:BatchStopJobRun"]
        Resource = [aws_glue_job.silver.arn, aws_glue_job.gold.arn]
      },
    ]
  })
}

# --------------------------------------------------------------------------- #
# EventBridge Scheduler: arranca la máquina de estados
# --------------------------------------------------------------------------- #
resource "aws_iam_role" "scheduler" {
  name               = "${local.name}-scheduler"
  assume_role_policy = data.aws_iam_policy_document.assume["scheduler"].json
}

resource "aws_iam_role_policy" "scheduler" {
  role = aws_iam_role.scheduler.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["states:StartExecution"]
      Resource = aws_sfn_state_machine.pipeline.arn
    }]
  })
}
