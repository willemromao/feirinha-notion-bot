resource "aws_sqs_queue" "receipts_dlq" {
  name                      = "${var.name}-receipts-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_sqs_queue" "receipts" {
  name                       = "${var.name}-receipts"
  visibility_timeout_seconds = 1080
  message_retention_seconds  = 345600
  sqs_managed_sse_enabled    = true
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.receipts_dlq.arn
    maxReceiveCount     = 5
  })

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_sqs_queue_redrive_allow_policy" "receipts_dlq" {
  queue_url = aws_sqs_queue.receipts_dlq.id
  redrive_allow_policy = jsonencode({
    redrivePermission = "byQueue"
    sourceQueueArns   = [aws_sqs_queue.receipts.arn]
  })
}

resource "aws_iam_role_policy" "webhook_queue" {
  name = "send-receipts"
  role = aws_iam_role.lambda.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "sqs:SendMessage"
      Resource = aws_sqs_queue.receipts.arn
    }]
  })
}

resource "aws_cloudwatch_log_group" "worker" {
  name              = "/aws/lambda/${var.name}-worker"
  retention_in_days = 30
}

resource "aws_iam_role" "worker" {
  name               = "${var.name}-worker"
  assume_role_policy = aws_iam_role.lambda.assume_role_policy
}

data "aws_iam_policy_document" "worker" {
  source_policy_documents = [data.aws_iam_policy_document.secrets_read.json]

  statement {
    actions   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
    resources = [aws_sqs_queue.receipts.arn]
  }

  statement {
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.updates.arn]
  }

  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.worker.arn}:*"]
  }
}

resource "aws_iam_role_policy" "worker" {
  name   = "process-receipts"
  role   = aws_iam_role.worker.name
  policy = data.aws_iam_policy_document.worker.json
}

resource "aws_lambda_function" "worker" {
  function_name                  = "${var.name}-worker"
  role                           = aws_iam_role.worker.arn
  handler                        = "worker_handler.lambda_handler"
  runtime                        = "python3.12"
  architectures                  = ["x86_64"]
  memory_size                    = 512
  timeout                        = 180
  filename                       = var.artifact
  reserved_concurrent_executions = var.worker_reserved_concurrency

  environment {
    variables = {
      APP_ENV             = var.environment
      SSM_PARAMETER_PATH  = local.parameter_path
      LOG_LEVEL           = var.log_level
      DYNAMODB_TABLE_NAME = aws_dynamodb_table.updates.name
      RECEIPT_QUEUE_ARN   = aws_sqs_queue.receipts.arn
    }
  }

  depends_on = [aws_iam_role_policy.worker]

  lifecycle {
    ignore_changes = [filename, source_code_hash]
  }
}

resource "aws_lambda_event_source_mapping" "receipts" {
  function_name           = var.use_live_aliases ? aws_lambda_alias.worker[0].arn : aws_lambda_function.worker.arn
  event_source_arn        = aws_sqs_queue.receipts.arn
  enabled                 = var.worker_enabled
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]

  scaling_config {
    maximum_concurrency = 2
  }
}
