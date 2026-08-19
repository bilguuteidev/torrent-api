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

variable "subnet_ids" {
  description = "Private application subnet IDs for the internal ALB and Fargate tasks."
  type        = list(string)
}

variable "alb_security_group_id" {
  description = "Security group allowing only Media API access to the internal ALB."
  type        = string
}

variable "task_security_group_id" {
  description = "Search API task security group."
  type        = string
}

variable "container_image" {
  description = "Immutable Search API ECR image URI (prefer a digest)."
  type        = string
}

variable "ecr_repository_arn" {
  description = "Search API ECR repository ARN."
  type        = string
}

variable "log_group_name" {
  description = "Pre-created KMS-encrypted CloudWatch log group name."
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
  description = "Search API health check path."
  type        = string
  default     = "/health"
}
