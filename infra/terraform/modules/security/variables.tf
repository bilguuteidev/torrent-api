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

variable "vpc_id" {
  description = "VPC in which security groups are created."
  type        = string
}

variable "vpc_cidr" {
  description = "VPC CIDR used only for DNS resolver egress where a security-group reference is not possible."
  type        = string
}

variable "cloudfront_origin_prefix_list_id" {
  description = "AWS-managed CloudFront origin-facing prefix list allowed to reach the public ALB."
  type        = string
}

variable "peer_port" {
  description = "Single TCP and UDP BitTorrent listen port exposed by each worker."
  type        = number
  default     = 51413

  validation {
    condition     = var.peer_port >= 1024 && var.peer_port <= 65535
    error_message = "peer_port must be an unprivileged TCP/UDP port."
  }
}
