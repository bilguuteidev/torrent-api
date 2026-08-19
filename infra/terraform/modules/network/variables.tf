variable "project" {
  description = "Project tag applied to every taggable resource."
  type        = string
}

variable "environment" {
  description = "Deployment environment tag, such as dev or production."
  type        = string
}

variable "managed_by" {
  description = "Value for the managed-by tag."
  type        = string
  default     = "terraform"
}

variable "vpc_cidr" {
  description = "IPv4 CIDR for the regional VPC."
  type        = string
  default     = "10.40.0.0/16"
}

variable "availability_zones" {
  description = "Exactly two Availability Zones used by the Stage 1 topology."
  type        = list(string)

  validation {
    condition     = length(var.availability_zones) == 2
    error_message = "Stage 1 requires exactly two Availability Zones."
  }
}

variable "public_subnet_cidrs" {
  description = "CIDRs for public ALB and NAT subnets, one per Availability Zone."
  type        = list(string)
  default     = ["10.40.0.0/24", "10.40.1.0/24"]
}

variable "app_subnet_cidrs" {
  description = "CIDRs for private Fargate application subnets."
  type        = list(string)
  default     = ["10.40.10.0/24", "10.40.11.0/24"]
}

variable "data_subnet_cidrs" {
  description = "CIDRs for isolated RDS data subnets."
  type        = list(string)
  default     = ["10.40.20.0/24", "10.40.21.0/24"]
}

variable "worker_subnet_cidrs" {
  description = "CIDRs for controlled P2P worker subnets. Workers receive public addresses only so inbound peer traffic can reach the explicitly allowed peer port."
  type        = list(string)
  default     = ["10.40.30.0/24", "10.40.31.0/24"]
}
