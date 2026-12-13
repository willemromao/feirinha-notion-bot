resource "aws_lambda_alias" "webhook" {
  count            = var.live_versions == null ? 0 : 1
  name             = "live"
  description      = "queue=1;checkpoint=1;baseline"
  function_name    = aws_lambda_function.bot.function_name
  function_version = var.live_versions.webhook

  lifecycle {
    prevent_destroy = true
    ignore_changes  = [function_version, description]
  }
}

resource "aws_lambda_alias" "worker" {
  count            = var.live_versions == null ? 0 : 1
  name             = "live"
  description      = "queue=1;checkpoint=1;baseline"
  function_name    = aws_lambda_function.worker.function_name
  function_version = var.live_versions.worker

  lifecycle {
    prevent_destroy = true
    ignore_changes  = [function_version, description]
  }
}

resource "aws_lambda_permission" "webhook_live" {
  count         = var.live_versions == null ? 0 : 1
  statement_id  = "AllowWebhookLive"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.bot.function_name
  qualifier     = aws_lambda_alias.webhook[0].name
  principal     = "apigateway.amazonaws.com"
  source_arn    = var.existing == null ? "${aws_apigatewayv2_api.webhook.execution_arn}/$default/POST/webhook" : var.existing.permission_source
}
