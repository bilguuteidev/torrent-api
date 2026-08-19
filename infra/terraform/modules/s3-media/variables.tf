variable "project" {
  description = "Project tag applied to every taggable resource and used in globally unique bucket names."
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

variable "enable_media_versioning" {
  description = "Enable S3 versioning for completed media. Leave false in dev unless recovery requirements justify the extra retained storage."
  type        = bool
  default     = false
}
