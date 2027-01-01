data "aws_partition" "current" {}
data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

locals {
  parameter_path = "/feirinha-notion-bot/${var.environment}/bot-config"
  parameter_arn  = "arn:${data.aws_partition.current.partition}:ssm:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:parameter${local.parameter_path}"
}

# Legacy keys remain protected until all parameter versions and other users are reviewed.
# Remove only in a separate retirement change after the migration runbook.
resource "aws_kms_key" "secrets" {
  description             = "Parameter Store configuration for feirinha-notion-bot ${var.environment}"
  enable_key_rotation     = true
  deletion_window_in_days = 30

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_kms_alias" "secrets" {
  name          = "alias/${var.name}-ssm"
  target_key_id = aws_kms_key.secrets.key_id
}

data "aws_iam_policy_document" "secrets_read" {
  statement {
    actions   = ["ssm:GetParameter"]
    resources = [local.parameter_arn]
  }

  # Retain decryption of legacy parameter versions during migration.
  statement {
    actions   = ["kms:Decrypt"]
    resources = [aws_kms_key.secrets.arn]

    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["ssm.${data.aws_region.current.region}.${data.aws_partition.current.dns_suffix}"]
    }
    condition {
      test     = "StringEquals"
      variable = "kms:EncryptionContext:PARAMETER_ARN"
      values   = [local.parameter_arn]
    }
  }
}

resource "aws_iam_role_policy" "secrets_read" {
  name   = "read-parameter-store"
  role   = aws_iam_role.lambda.name
  policy = data.aws_iam_policy_document.secrets_read.json
}

data "aws_iam_policy_document" "secrets_operator" {
  source_policy_documents = [data.aws_iam_policy_document.secrets_read.json]

  statement {
    actions   = ["ssm:PutParameter"]
    resources = [local.parameter_arn]
  }

  statement {
    actions   = ["kms:Encrypt"]
    resources = [aws_kms_key.secrets.arn]

    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["ssm.${data.aws_region.current.region}.${data.aws_partition.current.dns_suffix}"]
    }
    condition {
      test     = "StringEquals"
      variable = "kms:EncryptionContext:PARAMETER_ARN"
      values   = [local.parameter_arn]
    }
  }
}

resource "aws_iam_policy" "secrets_operator" {
  name   = "${var.name}-secrets-operator"
  policy = data.aws_iam_policy_document.secrets_operator.json
}

output "secrets_operator_policy_name" {
  value = aws_iam_policy.secrets_operator.name
}
