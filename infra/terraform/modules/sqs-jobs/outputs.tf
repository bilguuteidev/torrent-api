output "queue_arn" {
  description = "Job queue ARN."
  value       = aws_sqs_queue.jobs.arn
}

output "queue_url" {
  description = "Job queue URL."
  value       = aws_sqs_queue.jobs.url
}

output "queue_name" {
  description = "Job queue name."
  value       = aws_sqs_queue.jobs.name
}

output "dlq_arn" {
  description = "Dead-letter queue ARN."
  value       = aws_sqs_queue.dlq.arn
}

output "dlq_name" {
  description = "Dead-letter queue name."
  value       = aws_sqs_queue.dlq.name
}

output "kms_key_arn" {
  description = "KMS key ARN used by both queues."
  value       = aws_kms_key.sqs.arn
}
