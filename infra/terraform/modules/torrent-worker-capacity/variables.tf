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
  description = "ECS cluster name written to worker ECS agent configuration."
  type        = string
}

variable "vpc_id" {
  description = "VPC identifier."
  type        = string
}

variable "worker_subnet_ids" {
  description = "Controlled P2P subnet IDs. Workers are distributed deterministically across these subnets."
  type        = list(string)
}

variable "worker_subnet_availability_zones" {
  description = "Availability Zone corresponding to each controlled P2P worker subnet."
  type        = list(string)
}

variable "security_group_id" {
  description = "Worker instance security group with addressed ALB and explicit peer-port access."
  type        = string
}

variable "public_alb_listener_arn" {
  description = "Public ALB listener on which one worker-addressed rule is installed per worker."
  type        = string
}

variable "container_image" {
  description = "Immutable torrent-worker ECR image URI (prefer a digest)."
  type        = string
}

variable "ecr_repository_arn" {
  description = "Torrent worker ECR repository ARN."
  type        = string
}

variable "log_group_name" {
  description = "Pre-created KMS-encrypted CloudWatch log group name."
  type        = string
}

variable "worker_count" {
  description = "Number of stable worker slots. Terraform creates a volume, ASG, capacity provider, ECS service, target group, and addressed listener rule for each slot."
  type        = number
  default     = 1

  validation {
    condition     = var.worker_count >= 1 && var.worker_count <= 20 && floor(var.worker_count) == var.worker_count
    error_message = "worker_count must be a whole number between 1 and 20."
  }
}

variable "desired_count_per_worker" {
  description = "ECS desired task count for each stable worker slot. Use zero during secret/image/database bootstrap and one for normal operation; values above one are forbidden."
  type        = number
  default     = 1

  validation {
    condition     = contains([0, 1], var.desired_count_per_worker)
    error_message = "desired_count_per_worker must be zero or one."
  }
}

variable "instance_type" {
  description = "Network-optimized x86 worker type. c6in.4xlarge provides up to 50 Gbit/s networking and 25 Gbit/s EBS bandwidth for the approximately 8 Gbit/s nominal 1,000-stream planning case."
  type        = string
  default     = "c6in.4xlarge"
}

variable "ecs_ami_ssm_parameter" {
  description = "Regional SSM parameter for the ECS-optimized Amazon Linux 2023 AMI."
  type        = string
  default     = "/aws/service/ecs/optimized-ami/amazon-linux-2023/recommended/image_id"
}

variable "ebs_size_gib" {
  description = "Persistent hot-tier gp3 size per worker. Throughput and IOPS are provisioned independently."
  type        = number
  default     = 1024
}

variable "ebs_iops" {
  description = "Provisioned gp3 IOPS per worker volume."
  type        = number
  default     = 16000
}

variable "ebs_throughput_mibps" {
  description = "Provisioned gp3 throughput per worker volume in MiB/s. AWS caps gp3 at 1,000 MiB/s; real mixed torrent read/write capacity must be load tested."
  type        = number
  default     = 1000

  validation {
    condition     = var.ebs_throughput_mibps >= 125 && var.ebs_throughput_mibps <= 1000
    error_message = "gp3 throughput must be between 125 and 1,000 MiB/s."
  }
}

variable "peer_port" {
  description = "TCP and UDP BitTorrent listen port."
  type        = number
  default     = 51413
}

variable "job_queue_arn" {
  description = "SQS job queue ARN consumed by workers."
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

variable "media_bucket_arn" {
  description = "Private completed-media bucket ARN."
  type        = string
}

variable "media_bucket_name" {
  description = "Private completed-media bucket name."
  type        = string
}

variable "s3_kms_key_arn" {
  description = "KMS key ARN protecting completed media in S3."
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
  description = "KMS key ARN protecting database credentials."
  type        = string
}

variable "stream_token_secret_arn" {
  description = "Secrets Manager ARN for stream-token verification."
  type        = string
}

variable "stream_token_kms_key_arn" {
  description = "KMS key ARN protecting the stream-token secret."
  type        = string
}

variable "health_check_path" {
  description = "Torrent worker health check path."
  type        = string
  default     = "/health"
}
