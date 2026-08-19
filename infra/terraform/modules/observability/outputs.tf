output "log_group_names" {
  description = "Created CloudWatch log group names keyed by service."
  value       = { for service, group in aws_cloudwatch_log_group.service : service => group.name }
}

output "logs_kms_key_arn" {
  description = "KMS key ARN used by CloudWatch log groups."
  value       = aws_kms_key.logs.arn
}
