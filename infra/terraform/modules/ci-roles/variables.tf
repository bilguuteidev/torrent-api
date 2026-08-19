variable "project" {
  description = "Project tag applied to every taggable resource."
  type        = string
}

variable "environment" {
  description = "Deployment environment tag and GitHub environment claim."
  type        = string
}

variable "managed_by" {
  description = "Value for the managed-by tag."
  type        = string
  default     = "terraform"
}

variable "github_owner" {
  description = "GitHub organization or user that owns the repository."
  type        = string
}

variable "github_repository" {
  description = "GitHub repository name allowed to assume the deployment role."
  type        = string
}

variable "github_branch" {
  description = "GitHub branch ref allowed to assume the deployment role."
  type        = string
  default     = "main"
}

variable "create_oidc_provider" {
  description = "Create the account-wide GitHub OIDC provider. Set false when the account already has one and provide existing_oidc_provider_arn."
  type        = bool
  default     = true
}

variable "existing_oidc_provider_arn" {
  description = "Existing GitHub Actions OIDC provider ARN when create_oidc_provider is false."
  type        = string
  default     = null
}

variable "ecr_repository_arns" {
  description = "ECR repository ARNs to which CI may push immutable images."
  type        = list(string)
}

variable "terraform_state_bucket_name" {
  description = "Pre-created remote-state S3 bucket name."
  type        = string
}

variable "terraform_lock_table_name" {
  description = "Pre-created DynamoDB state-lock table name. DynamoDB is used only for Terraform locking, not application data."
  type        = string
}

variable "permissions_boundary_arn" {
  description = "Optional IAM permissions boundary ARN for the GitHub deployment role."
  type        = string
  default     = null
}
