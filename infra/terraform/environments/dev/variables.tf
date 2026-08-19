variable "aws_region" {
  description = "AWS Region for the Stage 1 application stack."
  type        = string
  default     = "ap-northeast-1"
}

variable "cloudfront_control_region" {
  description = "AWS control region for CloudFront-scoped WAF resources. AWS requires us-east-1."
  type        = string
  default     = "us-east-1"
}

variable "project" {
  description = "Project name and required project tag."
  type        = string
  default     = "torrent-media-platform"
}

variable "environment" {
  description = "Environment name and required environment tag."
  type        = string
  default     = "dev"
}

variable "managed_by" {
  description = "Required managed-by tag."
  type        = string
  default     = "terraform"
}

variable "vpc_cidr" {
  description = "IPv4 CIDR for the development VPC."
  type        = string
  default     = "10.40.0.0/16"
}

variable "worker_count" {
  description = "Stable worker slots. Stage 1 supports one or two; every added slot automatically receives addressed routing and a persistent volume."
  type        = number
  default     = 1

  validation {
    condition     = contains([1, 2], var.worker_count)
    error_message = "The Stage 1 development environment supports one or two workers."
  }
}

variable "deploy_workloads" {
  description = "Start ECS tasks. Set false for the first infrastructure apply, populate secrets/push images/run migrations, then set true."
  type        = bool
  default     = true
}

variable "worker_instance_type" {
  description = "Network-optimized EC2 type for torrent workers."
  type        = string
  default     = "c6in.4xlarge"
}

variable "worker_ebs_size_gib" {
  description = "Persistent gp3 hot-tier size for each worker."
  type        = number
  default     = 1024
}

variable "media_api_image_tag" {
  description = "Immutable Media API ECR image tag. Prefer setting a digest in production."
  type        = string
  default     = "bootstrap"
}

variable "search_api_image_tag" {
  description = "Immutable Search API ECR image tag."
  type        = string
  default     = "bootstrap"
}

variable "torrent_worker_image_tag" {
  description = "Immutable torrent-worker ECR image tag."
  type        = string
  default     = "bootstrap"
}

variable "cloudfront_public_key_pem" {
  description = "PEM RSA public key used to verify signed completed-media URLs. Its private counterpart belongs only in the provisioned Secrets Manager container."
  type        = string
  sensitive   = true
}

variable "github_owner" {
  description = "GitHub organization or user allowed to deploy through OIDC."
  type        = string
}

variable "github_repository" {
  description = "GitHub repository allowed to deploy through OIDC."
  type        = string
  default     = "torrent-api"
}

variable "github_branch" {
  description = "GitHub branch allowed to assume the deployment role."
  type        = string
  default     = "main"
}

variable "create_github_oidc_provider" {
  description = "Create the account-wide GitHub OIDC provider. Set false and supply an existing ARN if already present."
  type        = bool
  default     = true
}

variable "existing_github_oidc_provider_arn" {
  description = "Existing GitHub Actions OIDC provider ARN when creation is disabled."
  type        = string
  default     = null
}

variable "terraform_state_bucket_name" {
  description = "Pre-created S3 remote-state bucket. Null derives the documented account-qualified bootstrap name."
  type        = string
  default     = null
}

variable "terraform_lock_table_name" {
  description = "Pre-created DynamoDB table used only for Terraform state locking."
  type        = string
  default     = "torrent-media-platform-terraform-locks"
}
