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

variable "visibility_timeout_seconds" {
  description = "Visibility timeout for retryable download jobs. Workers must extend it while holding a long-running job."
  type        = number
  default     = 300
}

variable "message_retention_seconds" {
  description = "Retention period for source and dead-letter messages."
  type        = number
  default     = 1209600
}

variable "max_receive_count" {
  description = "Bounded number of receives before SQS moves a poison message to the DLQ. Duplicate delivery before this limit is normal at-least-once behavior."
  type        = number
  default     = 5

  validation {
    condition     = var.max_receive_count >= 2 && var.max_receive_count <= 20
    error_message = "max_receive_count must be between 2 and 20."
  }
}
