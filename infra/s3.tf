# --------------------------------------------------------------------------- #
# Bucket del lakehouse: bronze/ silver/ gold/ scripts/ tmp/
# --------------------------------------------------------------------------- #
resource "aws_s3_bucket" "lake" {
  bucket = local.lake_bucket
}

resource "aws_s3_bucket_public_access_block" "lake" {
  bucket                  = aws_s3_bucket.lake.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "lake" {
  bucket = aws_s3_bucket.lake.id
  versioning_configuration {
    status = "Enabled" # protege Bronze ante sobreescrituras o borrados accidentales
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "lake" {
  bucket = aws_s3_bucket.lake.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_ownership_controls" "lake" {
  bucket = aws_s3_bucket.lake.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "lake" {
  bucket = aws_s3_bucket.lake.id

  rule {
    id     = "expirar-temporales"
    status = "Enabled"
    filter {
      prefix = "tmp/"
    }
    expiration {
      days = 7
    }
  }

  rule {
    id     = "limpiar-versiones-antiguas"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 30
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 3
    }
  }

  depends_on = [aws_s3_bucket_versioning.lake]
}

# --------------------------------------------------------------------------- #
# Bucket de resultados de Athena
# --------------------------------------------------------------------------- #
resource "aws_s3_bucket" "athena" {
  bucket        = local.athena_bucket
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "athena" {
  bucket                  = aws_s3_bucket.athena.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "athena" {
  bucket = aws_s3_bucket.athena.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "athena" {
  bucket = aws_s3_bucket.athena.id
  rule {
    id     = "expirar-resultados"
    status = "Enabled"
    filter {}
    expiration {
      days = 30
    }
  }
}

# --------------------------------------------------------------------------- #
# Scripts de Glue
# --------------------------------------------------------------------------- #
resource "aws_s3_object" "glue_scripts" {
  for_each = {
    "silver_job.py"    = "${local.repo_root}/src/glue/silver_job.py"
    "gold_job.py"      = "${local.repo_root}/src/glue/gold_job.py"
    "xm_transforms.py" = "${local.repo_root}/src/glue/lib/xm_transforms.py"
  }

  bucket = aws_s3_bucket.lake.id
  key    = "${local.scripts_prefix}/${each.key}"
  source = each.value
  etag   = filemd5(each.value)
}
