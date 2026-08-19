output "service_name" {
  description = "ECS service name."
  value       = aws_ecs_service.this.name
}

output "internal_url" {
  description = "VPC-only Search API base URL consumed by Media API."
  value       = "http://${aws_lb.this.dns_name}"
}

output "task_role_arn" {
  description = "Least-privilege Search API task role ARN."
  value       = aws_iam_role.task.arn
}
