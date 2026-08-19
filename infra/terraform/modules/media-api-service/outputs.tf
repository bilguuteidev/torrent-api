output "service_name" {
  description = "ECS service name."
  value       = aws_ecs_service.this.name
}

output "alb_arn" {
  description = "Public ALB ARN."
  value       = aws_lb.this.arn
}

output "alb_arn_suffix" {
  description = "Public ALB ARN suffix used by CloudWatch metrics."
  value       = aws_lb.this.arn_suffix
}

output "alb_dns_name" {
  description = "Public ALB DNS name used only as the protected CloudFront origin."
  value       = aws_lb.this.dns_name
}

output "listener_arn" {
  description = "Public ALB listener ARN on which workers install addressed stream rules."
  value       = aws_lb_listener.this.arn
}

output "tmdb_secret_arn" {
  description = "TMDB bearer-token secret container ARN. Populate it outside Terraform."
  value       = aws_secretsmanager_secret.tmdb.arn
}

output "stream_token_secret_arn" {
  description = "Stream-token signing secret container ARN shared with workers. Populate it outside Terraform."
  value       = aws_secretsmanager_secret.stream_token.arn
}

output "cloudfront_signing_key_secret_arn" {
  description = "CloudFront signing private-key secret container ARN. Populate it outside Terraform."
  value       = aws_secretsmanager_secret.cloudfront_signing_key.arn
}

output "secrets_kms_key_arn" {
  description = "KMS key ARN protecting Media API application secrets."
  value       = aws_kms_key.secrets.arn
}

output "task_role_arn" {
  description = "Least-privilege Media API task role ARN."
  value       = aws_iam_role.task.arn
}
