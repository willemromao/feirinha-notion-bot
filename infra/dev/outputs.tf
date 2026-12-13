output "webhook_url" {
  value = module.bot.webhook_url
}

output "function_name" {
  value = module.bot.function_name
}

output "table_name" {
  value = module.bot.table_name
}

output "secrets_operator_policy_name" {
  value = module.bot.secrets_operator_policy_name
}

output "worker_function_name" {
  value = module.bot.worker_function_name
}

output "receipt_queue_url" {
  value = module.bot.receipt_queue_url
}

output "receipt_dlq_url" {
  value = module.bot.receipt_dlq_url
}
