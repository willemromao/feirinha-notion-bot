locals {
  function_name = var.existing == null ? var.name : var.existing.function_name
  table_name    = var.existing == null ? "${var.name}-updates" : var.existing.table_name
}

resource "aws_dynamodb_table" "updates" {
  name         = local.table_name
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "update_id"
  attribute {
    name = "update_id"
    type = "S"
  }
  ttl {
    attribute_name = "ttl"
    enabled        = true
  }
  tags = try(var.existing.table_tags, {})

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_cloudwatch_log_group" "lambda" {
  name              = "/aws/lambda/${local.function_name}"
  retention_in_days = var.existing == null ? 30 : var.existing.log_retention_days
  tags              = try(var.existing.log_tags, {})
}

resource "aws_iam_role" "lambda" {
  name = var.existing == null ? "${var.name}-lambda" : var.existing.role_name
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
  tags = try(var.existing.role_tags, {})

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_iam_role_policy" "updates" {
  name = var.existing == null ? "updates" : var.existing.policy_name
  role = aws_iam_role.lambda.name
  policy = var.existing != null && !var.worker_enabled ? var.existing.policy_json : jsonencode({
    Version = "2012-10-17"
    Statement = concat(
      var.worker_enabled ? [] : [{
        Effect   = "Allow"
        Action   = ["dynamodb:GetItem", "dynamodb:PutItem"]
        Resource = aws_dynamodb_table.updates.arn
      }],
      [{
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.lambda.arn}:*"
      }]
    )
  })
}

# Preserve the attachment created by SAM when adopting production.
resource "aws_iam_role_policy_attachment" "legacy_logs" {
  count      = var.existing == null ? 0 : 1
  role       = aws_iam_role.lambda.name
  policy_arn = var.existing.managed_policy_arn
}

resource "aws_lambda_function" "bot" {
  function_name = local.function_name
  role          = aws_iam_role.lambda.arn
  handler       = "lambda_handler.lambda_handler"
  runtime       = "python3.12"
  architectures = ["x86_64"]
  memory_size   = 512
  timeout       = 180
  filename      = var.artifact
  tags          = try(var.existing.function_tags, {})

  environment {
    variables = {
      APP_ENV             = var.environment
      SSM_PARAMETER_PATH  = local.parameter_path
      LOG_LEVEL           = var.log_level
      DYNAMODB_TABLE_NAME = aws_dynamodb_table.updates.name
      RECEIPT_QUEUE_URL   = aws_sqs_queue.receipts.url
    }
  }

  depends_on = [aws_iam_role_policy.updates, aws_iam_role_policy_attachment.legacy_logs, aws_iam_role_policy.secrets_read]

  lifecycle {
    prevent_destroy = true
    ignore_changes  = [filename, source_code_hash]
  }
}

resource "aws_apigatewayv2_api" "webhook" {
  name          = var.existing == null ? var.name : var.existing.api_name
  protocol_type = "HTTP"
  version       = try(var.existing.api_version, null)
  description   = try(var.existing.api_description, null)
  tags          = try(var.existing.api_tags, {})

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_apigatewayv2_integration" "lambda" {
  api_id                 = aws_apigatewayv2_api.webhook.id
  integration_type       = "AWS_PROXY"
  integration_method     = "POST"
  integration_uri        = var.use_live_aliases ? aws_lambda_alias.webhook[0].invoke_arn : (var.existing == null ? aws_lambda_function.bot.invoke_arn : var.existing.integration_uri)
  payload_format_version = "2.0"
  timeout_milliseconds   = var.existing == null ? 30000 : var.existing.integration_timeout

  depends_on = [aws_lambda_permission.webhook_live]
}

resource "aws_apigatewayv2_route" "webhook" {
  api_id    = aws_apigatewayv2_api.webhook.id
  route_key = "POST /webhook"
  target    = "integrations/${aws_apigatewayv2_integration.lambda.id}"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.webhook.id
  name        = "$default"
  auto_deploy = true
  tags        = try(var.existing.stage_tags, {})
}

resource "aws_lambda_permission" "webhook" {
  statement_id  = var.existing == null ? "AllowWebhook" : var.existing.permission_id
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.bot.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = var.existing == null ? "${aws_apigatewayv2_api.webhook.execution_arn}/$default/POST/webhook" : var.existing.permission_source
}
