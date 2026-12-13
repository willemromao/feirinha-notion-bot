output "webhook_url" {
  value = "${aws_apigatewayv2_api.webhook.api_endpoint}/webhook"
}

output "function_name" {
  value = aws_lambda_function.bot.function_name
}

output "table_name" {
  value = aws_dynamodb_table.updates.name
}

output "worker_function_name" {
  value = aws_lambda_function.worker.function_name
}

output "receipt_queue_url" {
  value = aws_sqs_queue.receipts.url
}

output "receipt_dlq_url" {
  value = aws_sqs_queue.receipts_dlq.url
}
