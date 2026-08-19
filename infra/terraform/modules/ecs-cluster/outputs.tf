output "cluster_id" {
  description = "ECS cluster identifier."
  value       = aws_ecs_cluster.this.id
}

output "cluster_arn" {
  description = "ECS cluster ARN."
  value       = aws_ecs_cluster.this.arn
}

output "cluster_name" {
  description = "ECS cluster name."
  value       = aws_ecs_cluster.this.name
}

output "repository_arns" {
  description = "ECR repository ARNs keyed by component name."
  value       = { for name, repository in aws_ecr_repository.this : name => repository.arn }
}

output "repository_urls" {
  description = "ECR repository URLs keyed by component name."
  value       = { for name, repository in aws_ecr_repository.this : name => repository.repository_url }
}
