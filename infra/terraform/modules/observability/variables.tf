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

variable "log_group_names" {
  description = "CloudWatch log group names keyed by service."
  type        = map(string)
}

variable "log_retention_days" {
  description = "CloudWatch log retention period."
  type        = number
  default     = 30
}

variable "queue_name" {
  description = "SQS job queue name."
  type        = string
}

variable "dlq_name" {
  description = "SQS dead-letter queue name."
  type        = string
}

variable "alb_arn_suffix" {
  description = "Public ALB ARN suffix used by CloudWatch metrics."
  type        = string
}

variable "rds_instance_id" {
  description = "RDS instance identifier."
  type        = string
}

variable "ecs_cluster_name" {
  description = "ECS cluster name used for Container Insights metrics."
  type        = string
}

variable "ecs_services" {
  description = "Desired ECS task count keyed by service name."
  type        = map(number)
}

variable "worker_volume_ids" {
  description = "EBS volume IDs keyed by stable worker ID."
  type        = map(string)
  default     = {}
}

variable "sqs_oldest_message_threshold_seconds" {
  description = "Alarm threshold for the oldest queued job."
  type        = number
  default     = 300
}

variable "rds_free_storage_threshold_bytes" {
  description = "Alarm threshold for remaining RDS storage bytes."
  type        = number
  default     = 10737418240
}

variable "rds_cpu_threshold_percent" {
  description = "Alarm threshold for average RDS CPU utilization."
  type        = number
  default     = 80
}

variable "worker_ebs_throughput_threshold_percent" {
  description = "Alarm threshold for EBS volume throughput utilization."
  type        = number
  default     = 80
}

variable "worker_ebs_provisioned_throughput_mibps" {
  description = "Provisioned gp3 throughput per worker, used to convert byte counters into a utilization threshold."
  type        = number
  default     = 1000
}

variable "worker_free_space_threshold_percent" {
  description = "Alarm when worker-published EBSFreePercent drops below this value."
  type        = number
  default     = 15
}
