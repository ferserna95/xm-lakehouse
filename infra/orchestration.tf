# --------------------------------------------------------------------------- #
# Pipeline: Lambda (Bronze) -> Glue Silver -> Glue Gold
# --------------------------------------------------------------------------- #
resource "aws_sfn_state_machine" "pipeline" {
  name     = "${local.name}-pipeline"
  role_arn = aws_iam_role.states.arn

  definition = jsonencode({
    Comment = "Lakehouse XM: ingesta diaria y refresco de Silver y Gold"
    StartAt = "OmitirIngesta"
    States = {
      # Backfill: si la ingesta ya se hizo con la CLI, se entra directo a Silver con
      # {"skip_ingest": true, "start_date": "YYYY-MM-DD", "end_date": "YYYY-MM-DD"}
      OmitirIngesta = {
        Type = "Choice"
        Choices = [{
          And = [
            { Variable = "$.skip_ingest", IsPresent = true },
            { Variable = "$.skip_ingest", BooleanEquals = true },
          ]
          Next = "VentanaManual"
        }]
        Default = "IngestaBronze"
      }
      VentanaManual = {
        Type = "Pass"
        Parameters = {
          "start_date.$" = "$.start_date"
          "end_date.$"   = "$.end_date"
        }
        ResultPath = "$.ingesta"
        Next       = "TransformarSilver"
      }
      IngestaBronze = {
        Type     = "Task"
        Resource = "arn:aws:states:::lambda:invoke"
        Parameters = {
          FunctionName = aws_lambda_function.ingest.arn
          "Payload.$"  = "$"
        }
        ResultSelector = {
          "start_date.$"      = "$.Payload.start_date"
          "end_date.$"        = "$.Payload.end_date"
          "objects_written.$" = "$.Payload.objects_written"
        }
        ResultPath = "$.ingesta"
        Retry = [{
          ErrorEquals     = ["Lambda.ServiceException", "Lambda.TooManyRequestsException", "Lambda.SdkClientException"]
          IntervalSeconds = 30
          MaxAttempts     = 3
          BackoffRate     = 2
        }]
        Next = "TransformarSilver"
      }
      TransformarSilver = {
        Type     = "Task"
        Resource = "arn:aws:states:::glue:startJobRun.sync"
        Parameters = {
          JobName = aws_glue_job.silver.name
          Arguments = {
            "--START_DATE.$" = "$.ingesta.start_date"
            "--END_DATE.$"   = "$.ingesta.end_date"
          }
        }
        ResultPath = null
        Next       = "ConstruirGold"
      }
      ConstruirGold = {
        Type       = "Task"
        Resource   = "arn:aws:states:::glue:startJobRun.sync"
        Parameters = { JobName = aws_glue_job.gold.name }
        ResultPath = null
        End        = true
      }
    }
  })
}

resource "aws_scheduler_schedule" "daily" {
  name                         = "${local.name}-diario"
  schedule_expression          = var.schedule_cron
  schedule_expression_timezone = "America/Bogota"
  state                        = var.schedule_enabled ? "ENABLED" : "DISABLED"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_sfn_state_machine.pipeline.arn
    role_arn = aws_iam_role.scheduler.arn
    input    = jsonencode({ lookback_days = var.lookback_days })
  }
}

# --------------------------------------------------------------------------- #
# Alertas
# --------------------------------------------------------------------------- #
resource "aws_sns_topic" "alerts" {
  name = "${local.name}-alertas"
}

resource "aws_sns_topic_subscription" "email" {
  count     = var.alert_email == "" ? 0 : 1
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

resource "aws_sns_topic_policy" "alerts" {
  arn = aws_sns_topic.alerts.arn
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "events.amazonaws.com" }
      Action    = "sns:Publish"
      Resource  = aws_sns_topic.alerts.arn
    }]
  })
}

resource "aws_cloudwatch_event_rule" "pipeline_failed" {
  name = "${local.name}-pipeline-fallido"
  event_pattern = jsonencode({
    source      = ["aws.states"]
    detail-type = ["Step Functions Execution Status Change"]
    detail = {
      stateMachineArn = [aws_sfn_state_machine.pipeline.arn]
      status          = ["FAILED", "TIMED_OUT", "ABORTED"]
    }
  })
}

resource "aws_cloudwatch_event_target" "pipeline_failed" {
  rule = aws_cloudwatch_event_rule.pipeline_failed.name
  arn  = aws_sns_topic.alerts.arn
}

resource "aws_budgets_budget" "monthly" {
  count        = var.monthly_budget_usd > 0 && var.alert_email != "" ? 1 : 0
  name         = "${local.name}-presupuesto"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.alert_email]
  }
}
