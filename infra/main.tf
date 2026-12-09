data "aws_caller_identity" "current" {}

locals {
  name       = "${var.project}-${var.environment}"
  account_id = data.aws_caller_identity.current.account_id
  repo_root  = abspath("${path.module}/..")

  lake_bucket    = "${local.name}-lake-${local.account_id}"
  athena_bucket  = "${local.name}-athena-${local.account_id}"
  scripts_prefix = "scripts/glue"

  silver_db = replace("${var.project}_${var.environment}_silver", "-", "_")
  gold_db   = replace("${var.project}_${var.environment}_gold", "-", "_")
}
