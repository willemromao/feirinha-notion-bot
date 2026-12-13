resource "aws_iam_role" "pipeline" {
  name = local.name
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "codepipeline.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = { StringEquals = { "aws:SourceAccount" = var.account_id, "aws:SourceArn" = local.pipeline_arn } }
    }]
  })
}
resource "aws_iam_role_policy" "pipeline" {
  role = aws_iam_role.pipeline.name
  name = "run-pipeline"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["codeconnections:UseConnection", "codestar-connections:UseConnection"]
        Resource = aws_codeconnections_connection.github.arn
      },
      {
        Effect   = "Allow"
        Action   = ["codebuild:StartBuild", "codebuild:BatchGetBuilds"]
        Resource = values(local.project_arns)
      },
      {
        Effect   = "Allow"
        Action   = ["s3:GetBucketVersioning", "s3:GetBucketLocation"]
        Resource = aws_s3_bucket.artifacts.arn
      },
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:GetObjectVersion", "s3:PutObject"]
        Resource = local.input_prefixes
      },
      {
        Effect    = "Allow"
        Action    = ["kms:Decrypt", "kms:GenerateDataKey", "kms:Encrypt"]
        Resource  = data.aws_kms_alias.s3.target_key_arn
        Condition = local.kms_conditions
      },
    ]
  })
}

resource "aws_iam_role" "build" {
  for_each = local.projects
  name     = "${local.name}-${each.key}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "codebuild.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = { StringEquals = { "aws:SourceAccount" = var.account_id, "aws:SourceArn" = local.project_arns[each.key] } }
    }]
  })
}

resource "aws_iam_role_policy" "build_base" {
  for_each = local.projects
  role     = aws_iam_role.build[each.key].name
  name     = "artifacts-and-logs"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.build[each.key].arn}:*"
      },
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:GetObjectVersion"]
        Resource = local.input_prefixes
      },
      {
        Effect    = "Allow"
        Action    = ["kms:Decrypt", "kms:GenerateDataKey"]
        Resource  = data.aws_kms_alias.s3.target_key_arn
        Condition = local.kms_conditions
      },
      ], [for statement in [
        {
          Effect   = "Allow"
          Action   = ["s3:PutObject"]
          Resource = concat(local.input_prefixes, local.zip_objects)
        },
        ] : statement if each.key == "build"], [for statement in [
        {
          Effect   = "Allow"
          Action   = ["s3:GetObject", "s3:GetObjectVersion"]
          Resource = concat(local.zip_objects, each.key == "prod" ? ["${aws_s3_bucket.artifacts.arn}/releases/*/dev/verified.json"] : [])
        },
        {
          Effect   = "Allow"
          Action   = ["s3:PutObject"]
          Resource = "${aws_s3_bucket.artifacts.arn}/releases/*/${each.key}/*"
        },
    ] : statement if each.key != "build"])
  })
}

resource "aws_iam_role_policy" "deploy" {
  for_each = var.targets
  role     = aws_iam_role.build[each.key].name
  name     = "publish-${each.key}"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([
      {
        Effect   = "Allow"
        Action   = ["lambda:UpdateFunctionCode", "lambda:PublishVersion"]
        Resource = local.function_arns[each.key]
      },
      {
        Effect   = "Allow"
        Action   = ["lambda:UpdateAlias"]
        Resource = local.function_arns[each.key]
      },
      {
        Effect   = "Allow"
        Action   = ["lambda:GetFunctionConfiguration", "lambda:GetAlias"]
        Resource = flatten([for arn in local.function_arns[each.key] : [arn, "${arn}:*"]])
      },
      {
        Effect   = "Allow"
        Action   = ["lambda:InvokeFunction"]
        Resource = [for arn in local.function_arns[each.key] : "${arn}:*"]
      },
      {
        Effect   = "Allow"
        Action   = ["lambda:GetEventSourceMapping"]
        Resource = "arn:${local.partition}:lambda:${var.region}:${var.account_id}:event-source-mapping:${each.value.queue_mapping_id}"
      },
      {
        Effect   = "Allow"
        Action   = ["apigateway:GET"]
        Resource = "arn:${local.partition}:apigateway:${var.region}::/apis/${each.value.api_id}/integrations/${each.value.api_integration_id}"
      },
      ], [for statement in [
        {
          Effect   = "Allow"
          Action   = ["lambda:GetAlias", "lambda:GetFunctionConfiguration"]
          Resource = flatten([for arn in local.function_arns.dev : [arn, "${arn}:*"]])
        },
        {
          Effect   = "Allow"
          Action   = ["codepipeline:GetPipelineState", "codepipeline:ListActionExecutions"]
          Resource = local.pipeline_arn
        },
        {
          Effect   = "Allow"
          Action   = ["codepipeline:DisableStageTransition", "codepipeline:EnableStageTransition"]
          Resource = "${local.pipeline_arn}/DeployDEV"
        },
    ] : statement if each.key == "prod"])
  })
}

resource "aws_iam_policy" "approval" {
  name = "${local.name}-approve-prod"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["codepipeline:GetPipeline", "codepipeline:GetPipelineState", "codepipeline:GetPipelineExecution", "codepipeline:ListPipelineExecutions", "codepipeline:ListActionExecutions"]
        Resource = local.pipeline_arn
      },
      {
        Effect   = "Allow"
        Action   = ["lambda:GetAlias", "lambda:GetFunctionConfiguration"]
        Resource = flatten([for arn in local.function_arns.dev : [arn, "${arn}:*"]])
      },
      {
        Effect   = "Allow"
        Action   = ["codepipeline:ListPipelines"]
        Resource = "*"
      },
      {
        Effect   = "Allow"
        Action   = ["codepipeline:PutApprovalResult"]
        Resource = "${local.pipeline_arn}/Approval/ApprovePROD"
      },
    ]
  })
}

resource "aws_iam_user_policy_attachment" "approval" {
  count      = var.approver_user_name == null ? 0 : 1
  user       = var.approver_user_name
  policy_arn = aws_iam_policy.approval.arn
}
