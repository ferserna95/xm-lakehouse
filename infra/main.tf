data "aws_caller_identity" "current" {}

locals {
  name       = "${var.project}-${var.environment}"
  account_id = data.aws_caller_identity.current.account_id
  repo_root  = "${path.module}/.." # ruta relativa: igual en Windows y en GitHub Actions

  lake_bucket    = "${local.name}-lake-${local.account_id}"
  athena_bucket  = "${local.name}-athena-${local.account_id}"
  scripts_prefix = "scripts/glue"

  silver_db = replace("${var.project}_${var.environment}_silver", "-", "_")
  gold_db   = replace("${var.project}_${var.environment}_gold", "-", "_")
}
