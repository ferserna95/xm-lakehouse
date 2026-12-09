# --------------------------------------------------------------------------- #
# Bootstrap: lo que debe existir ANTES de que GitHub Actions pueda desplegar.
#   1. Bucket S3 para el estado remoto de Terraform del stack principal.
#   2. Proveedor OIDC de GitHub en IAM (credenciales temporales, sin claves).
#   3. Dos roles: "plan" (solo lectura, para pull requests) y
#      "deploy" (aplica cambios, solo desde el ambiente protegido "produccion").
#
# Se aplica una sola vez desde tu PC:  terraform -chdir=infra/bootstrap apply
# Su propio estado es local y pequeño (infra/bootstrap/terraform.tfstate, ignorado por git).
# --------------------------------------------------------------------------- #
terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.70"
    }
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project   = "xm-lakehouse"
      Component = "bootstrap"
      ManagedBy = "terraform"
    }
  }
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "github_repo" {
  description = "Repositorio autorizado a asumir los roles, formato owner/repo"
  type        = string
  default     = "ferserna95/xm-lakehouse"
}

variable "github_owner_id" {
  description = "ID numérico inmutable del dueño del repositorio (aparece en el claim sub del token OIDC)"
  type        = string
  default     = "144298024"
}

variable "github_repo_id" {
  description = "ID numérico inmutable del repositorio (aparece en el claim sub del token OIDC)"
  type        = string
  default     = "1489244054"
}

variable "deploy_environment" {
  description = "Ambiente de GitHub (con aprobación manual) desde el que se permite desplegar"
  type        = string
  default     = "produccion"
}

data "aws_caller_identity" "current" {}

locals {
  account_id   = data.aws_caller_identity.current.account_id
  state_bucket = "xm-lakehouse-tfstate-${local.account_id}"
  oidc_host    = "token.actions.githubusercontent.com"

  # GitHub puede emitir el claim "sub" con el nombre del repositorio o con su forma
  # inmutable, que incluye IDs numéricos: repo:owner@ID/repo@ID:... La forma con IDs
  # impide que alguien que recree un repositorio con el mismo nombre herede el acceso.
  repo_name = split("/", var.github_repo)[1]
  owner     = split("/", var.github_repo)[0]
  subject_prefixes = [
    "repo:${var.github_repo}",
    "repo:${local.owner}@${var.github_owner_id}/${local.repo_name}@${var.github_repo_id}",
  ]
}

# --------------------------------------------------------------------------- #
# Estado remoto
# --------------------------------------------------------------------------- #
resource "aws_s3_bucket" "tfstate" {
  bucket = local.state_bucket

  lifecycle {
    prevent_destroy = true # perder el estado obliga a reimportar toda la infraestructura
  }
}

resource "aws_s3_bucket_versioning" "tfstate" {
  bucket = aws_s3_bucket.tfstate.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "tfstate" {
  bucket = aws_s3_bucket.tfstate.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "tfstate" {
  bucket                  = aws_s3_bucket.tfstate.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# --------------------------------------------------------------------------- #
# OIDC: GitHub emite un token firmado por ejecución; AWS lo canjea por
# credenciales temporales de un rol. No hay claves de acceso guardadas.
# --------------------------------------------------------------------------- #
resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://${local.oidc_host}"
  client_id_list = ["sts.amazonaws.com"]
  # AWS valida a GitHub con su propio almacén de CAs; las huellas se mantienen
  # por compatibilidad con versiones del proveedor que aún las exigen.
  thumbprint_list = [
    "6938fd4d98bab03faadb97b34396831e3780aea1",
    "1c58a3a8518e8759bf075b76b750d4f2df264fcd",
  ]
}

data "aws_iam_policy_document" "trust" {
  for_each = {
    plan   = [for p in local.subject_prefixes : "${p}:pull_request"]
    deploy = [for p in local.subject_prefixes : "${p}:environment:${var.deploy_environment}"]
    dbt    = [for p in local.subject_prefixes : "${p}:ref:refs/heads/main"]
  }

  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "${local.oidc_host}:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "${local.oidc_host}:sub"
      values   = each.value
    }
  }
}

resource "aws_iam_role" "github" {
  for_each             = data.aws_iam_policy_document.trust
  name                 = "xm-lakehouse-github-${each.key}"
  assume_role_policy   = each.value.json
  max_session_duration = 3600
}

# Plan: solo lectura de la cuenta + lectura/escritura del estado (el lock es un archivo en S3).
resource "aws_iam_role_policy_attachment" "plan_readonly" {
  role       = aws_iam_role.github["plan"].name
  policy_arn = "arn:aws:iam::aws:policy/ReadOnlyAccess"
}

# Deploy: Terraform crea roles IAM, buckets, Lambda, Glue, etc. En una empresa se
# acotaría a esos servicios; aquí el control está en la confianza (solo el
# ambiente "produccion", que exige aprobación manual en GitHub).
resource "aws_iam_role_policy_attachment" "deploy_admin" {
  role       = aws_iam_role.github["deploy"].name
  policy_arn = "arn:aws:iam::aws:policy/AdministratorAccess"
}

resource "aws_iam_role_policy" "state_access" {
  for_each = { for k, r in aws_iam_role.github : k => r if k != "dbt" }
  name     = "terraform-state"
  role     = each.value.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = aws_s3_bucket.tfstate.arn
      },
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = "${aws_s3_bucket.tfstate.arn}/*"
      },
    ]
  })
}

# --------------------------------------------------------------------------- #
# dbt: rol de mínimo privilegio para ejecutar dbt build a diario desde main.
# Puede consultar con Athena, leer Silver y la Gold de Glue, y escribir solo en
# su base de datos (xm_lakehouse_dev_dbt) y en su prefijo del lake (dbt/).
# --------------------------------------------------------------------------- #
locals {
  lake_bucket   = "xm-lakehouse-dev-lake-${local.account_id}"
  athena_bucket = "xm-lakehouse-dev-athena-${local.account_id}"
  glue_arn      = "arn:aws:glue:${var.region}:${local.account_id}"
}

resource "aws_iam_role_policy" "dbt" {
  name = "dbt-athena"
  role = aws_iam_role.github["dbt"].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "Athena"
        Effect = "Allow"
        Action = [
          "athena:StartQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults",
          "athena:StopQueryExecution", "athena:GetWorkGroup", "athena:GetDataCatalog",
          "athena:GetDatabase", "athena:GetTableMetadata", "athena:ListDatabases", "athena:ListTableMetadata",
        ]
        Resource = [
          "arn:aws:athena:${var.region}:${local.account_id}:workgroup/xm-lakehouse-dev",
          "arn:aws:athena:${var.region}:${local.account_id}:datacatalog/AwsDataCatalog",
        ]
      },
      {
        Sid    = "GlueLectura"
        Effect = "Allow"
        Action = [
          "glue:GetCatalogImportStatus", "glue:GetDatabase", "glue:GetDatabases",
          "glue:GetTable", "glue:GetTables", "glue:GetPartition", "glue:GetPartitions", "glue:BatchGetPartition",
          "glue:GetTableVersion", "glue:GetTableVersions",
        ]
        Resource = [
          # Solo metadatos de lectura: Glue exige permiso sobre todas las bases que
          # devuelve GetDatabases, y dbt lista el catálogo para descubrir relaciones.
          "${local.glue_arn}:catalog",
          "${local.glue_arn}:database/*",
          "${local.glue_arn}:table/*/*",
        ]
      },
      {
        Sid    = "GlueEscrituraSoloDbt"
        Effect = "Allow"
        Action = [
          "glue:CreateDatabase", "glue:UpdateDatabase",
          "glue:CreateTable", "glue:UpdateTable", "glue:DeleteTable", "glue:BatchDeleteTable",
          "glue:DeleteTableVersion", "glue:BatchDeleteTableVersion",
          "glue:CreatePartition", "glue:BatchCreatePartition", "glue:UpdatePartition",
          "glue:DeletePartition", "glue:BatchDeletePartition",
        ]
        Resource = [
          "${local.glue_arn}:catalog",
          "${local.glue_arn}:database/xm_lakehouse_dev_dbt",
          "${local.glue_arn}:table/xm_lakehouse_dev_dbt/*",
        ]
      },
      {
        Sid      = "ListarBuckets"
        Effect   = "Allow"
        Action   = ["s3:ListBucket", "s3:GetBucketLocation", "s3:ListBucketMultipartUploads"]
        Resource = ["arn:aws:s3:::${local.lake_bucket}", "arn:aws:s3:::${local.athena_bucket}"]
      },
      {
        Sid    = "LeerSilverYGold"
        Effect = "Allow"
        Action = ["s3:GetObject"]
        Resource = [
          "arn:aws:s3:::${local.lake_bucket}/silver/*",
          "arn:aws:s3:::${local.lake_bucket}/gold/*",
        ]
      },
      {
        Sid    = "EscribirDbtYResultados"
        Effect = "Allow"
        Action = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"]
        Resource = [
          "arn:aws:s3:::${local.lake_bucket}/dbt/*",
          "arn:aws:s3:::${local.athena_bucket}/*",
        ]
      },
    ]
  })
}

output "dbt_role_arn" {
  value = aws_iam_role.github["dbt"].arn
}

output "state_bucket" {
  value = aws_s3_bucket.tfstate.id
}

output "plan_role_arn" {
  value = aws_iam_role.github["plan"].arn
}

output "deploy_role_arn" {
  value = aws_iam_role.github["deploy"].arn
}
