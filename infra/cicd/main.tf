terraform {
  required_version = ">= 1.10, < 2.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
  backend "s3" {
    key                  = "cicd/terraform.tfstate"
    workspace_key_prefix = "cicd/workspaces"
    use_lockfile         = true
    encrypt              = true
  }
}

variable "environment" {
  type    = string
  default = "cicd"
  validation {
    condition     = var.environment == "cicd"
    error_message = "This state must be identified as cicd."
  }
}
variable "region" {
  type = string
}
variable "account_id" {
  type = string
}
variable "targets" {
  type = map(object({
    webhook_function   = string
    worker_function    = string
    api_id             = string
    api_integration_id = string
    queue_mapping_id   = string
  }))
  validation {
    condition = (
      toset(keys(var.targets)) == toset(["dev", "prod"]) &&
      length(distinct(flatten([for target in values(var.targets) : [target.webhook_function, target.worker_function]]))) == 4 &&
      try(var.targets.dev.api_id != var.targets.prod.api_id && var.targets.dev.queue_mapping_id != var.targets.prod.queue_mapping_id, false)
    )
    error_message = "Provide separate DEV and PROD targets."
  }
}
variable "pipeline_enabled" {
  type    = bool
  default = false
}
variable "release_ready" {
  type    = bool
  default = false
  validation {
    condition     = !var.release_ready || var.pipeline_enabled
    error_message = "Enable the pipeline before enabling release builds."
  }
}
variable "approver_user_name" {
  type    = string
  default = null
}

provider "aws" {
  region              = var.region
  allowed_account_ids = [var.account_id]
}

data "aws_partition" "current" {}
data "aws_kms_alias" "s3" {
  name = "alias/aws/s3"
}

locals {
  partition      = data.aws_partition.current.partition
  name           = "feirinha-cd"
  bucket_name    = "feirinha-cd-artifacts-${var.account_id}-${var.region}"
  pipeline_arn   = "arn:${local.partition}:codepipeline:${var.region}:${var.account_id}:${local.name}"
  projects       = toset(["build", "dev", "prod"])
  functions      = { for env, target in var.targets : env => [target.webhook_function, target.worker_function] }
  function_arns  = { for env, funcs in local.functions : env => [for fn in funcs : "arn:${local.partition}:lambda:${var.region}:${var.account_id}:function:${fn}"] }
  project_arns   = { for project in local.projects : project => "arn:${local.partition}:codebuild:${var.region}:${var.account_id}:project/${local.name}-${project}" }
  input_prefixes = ["${aws_s3_bucket.artifacts.arn}/${local.name}/*"]
  zip_objects    = ["${aws_s3_bucket.artifacts.arn}/releases/*/lambda.zip", "${aws_s3_bucket.artifacts.arn}/releases/*/manifest.json"]
  kms_conditions = {
    StringEquals = { "kms:ViaService" = "s3.${var.region}.${data.aws_partition.current.dns_suffix}" }
    StringLike   = { "kms:EncryptionContext:aws:s3:arn" = ["${aws_s3_bucket.artifacts.arn}/*"] }
  }
}

resource "aws_codeconnections_connection" "github" {
  name          = local.name
  provider_type = "GitHub"
}

resource "aws_s3_bucket" "artifacts" {
  bucket = local.bucket_name
  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket_public_access_block" "artifacts" {
  bucket                  = aws_s3_bucket.artifacts.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = data.aws_kms_alias.s3.target_key_arn
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  rule {
    id     = "expire-artifacts-and-evidence"
    status = "Enabled"
    filter {}
    expiration {
      days = 90
    }
    noncurrent_version_expiration {
      noncurrent_days = 90
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}

resource "aws_s3_bucket_policy" "transport" {
  bucket = aws_s3_bucket.artifacts.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:*"
        Resource  = [aws_s3_bucket.artifacts.arn, "${aws_s3_bucket.artifacts.arn}/*"]
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      },
      {
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:PutObject"
        Resource  = "${aws_s3_bucket.artifacts.arn}/releases/*"
        Condition = { StringNotEquals = { "s3:if-none-match" = "*" } }
      },
    ]
  })
}
