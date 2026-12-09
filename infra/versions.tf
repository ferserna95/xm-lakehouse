terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.70"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.4"
    }
  }

  # Estado remoto en S3 (creado por infra/bootstrap). El bucket se pasa al iniciar:
  #   terraform -chdir=infra init -backend-config=backend.hcl
  # use_lockfile guarda el bloqueo como un archivo en S3 (Terraform >= 1.10, sin DynamoDB).
  backend "s3" {
    key          = "xm-lakehouse/dev/terraform.tfstate"
    region       = "us-east-1"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project     = var.project
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}
