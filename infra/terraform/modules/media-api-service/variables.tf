variable "project" {
  description = "Project tag applied to every taggable resource."
  type        = string
}

variable "environment" {
  description = "Deployment environment tag."
  type        = string
}

variable "managed_by" {
  description = "Value for the managed-by tag."
  type        = string
  default     = "terraform"
}

variable "ecs_cluster_id" {
  description = "ECS cluster identifier."
  type        = string
}

variable "ecs_cluster_name" {
  description = "ECS cluster name used by Application Auto Scaling."
  type        = string
}

variable "vpc_id" {
  description = "VPC identifier."
  type        = string
}

variable "public_subnet_ids" {
  description = "Public subnet IDs for the internet-facing ALB."
  type        = list(string)
}

variable "app_subnet_ids" {
  description = "Private application subnet IDs for Media API Fargate tasks."
  type        = list(string)
}

variable "alb_security_group_id" {
  description = "Public ALB security group restricted to CloudFront origin-facing addresses."
  type        = string
}

variable "task_security_group_id" {
  description = "Media API task security group."
  type        = string
}

variable "container_image" {
  description = "Immutable Media API ECR image URI (prefer a digest)."
  type        = string
}

variable "ecr_repository_arn" {
  description = "Media API ECR repository ARN."
  type        = string
}

variable "log_group_name" {
  description = "Pre-created KMS-encrypted CloudWatch log group name."
  type        = string
}

variable "search_api_url" {
  description = "Internal Search API load-balancer URL."
  type        = string
}

variable "database_host" {
  description = "Private PostgreSQL hostname."
  type        = string
}

variable "database_name" {
  description = "PostgreSQL database name."
  type        = string
}

variable "database_secret_arn" {
  description = "Secrets Manager ARN for AWS-managed database credentials."
  type        = string
  sensitive   = true
}

variable "database_kms_key_arn" {
  description = "KMS key ARN protecting the database credential secret."
  type        = string
}

variable "job_queue_arn" {
  description = "SQS job queue ARN to which Media API may send."
  type        = string
}

variable "job_queue_url" {
  description = "SQS job queue URL."
  type        = string
}

variable "sqs_kms_key_arn" {
  description = "KMS key ARN protecting SQS jobs."
  type        = string
}

variable "desired_count" {
  description = "Normal desired task count across two Availability Zones."
  type        = number
  default     = 2
}

variable "minimum_count" {
  description = "Autoscaling minimum task count."
  type        = number
  default     = 2
}

variable "maximum_count" {
  description = "Autoscaling maximum task count."
  type        = number
  default     = 6
}

variable "cpu" {
  description = "Fargate task CPU units."
  type        = number
  default     = 512
}

variable "memory" {
  description = "Fargate task memory in MiB."
  type        = number
  default     = 1024
}

variable "health_check_path" {
  description = "Media API health check path."
  type        = string
  default     = "/health"
}
