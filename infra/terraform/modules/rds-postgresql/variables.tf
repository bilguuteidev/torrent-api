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

variable "subnet_ids" {
  description = "Private data subnet IDs in at least two Availability Zones."
  type        = list(string)
}

variable "security_group_id" {
  description = "RDS security group that allows only Media API and torrent workers."
  type        = string
}

variable "database_name" {
  description = "Initial PostgreSQL database name."
  type        = string
  default     = "media_platform"
}

variable "master_username" {
  description = "PostgreSQL master username; AWS generates and stores its password in Secrets Manager."
  type        = string
  default     = "media_admin"
}

variable "instance_class" {
  description = "RDS instance class for the Stage 1 PostgreSQL deployment."
  type        = string
  default     = "db.t4g.medium"
}

variable "allocated_storage_gib" {
  description = "Initial gp3 database storage in GiB."
  type        = number
  default     = 100
}

variable "max_allocated_storage_gib" {
  description = "Storage autoscaling ceiling in GiB."
  type        = number
  default     = 500
}

variable "backup_retention_days" {
  description = "Automated backup retention period."
  type        = number
  default     = 7
}

variable "deletion_protection" {
  description = "Protect the database from Terraform deletion. Enable outside disposable development environments."
  type        = bool
  default     = false
}

variable "skip_final_snapshot" {
  description = "Skip a final snapshot during deletion. Keep true only for disposable development environments."
  type        = bool
  default     = true
}
