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

variable "player_bucket_regional_domain_name" {
  description = "Private player bucket regional domain name."
  type        = string
}

variable "media_bucket_regional_domain_name" {
  description = "Private completed-media bucket regional domain name."
  type        = string
}

variable "alb_dns_name" {
  description = "Public ALB DNS name used as the API and active-stream origin."
  type        = string
}

variable "cloudfront_public_key_pem" {
  description = "PEM-encoded RSA public key whose private counterpart Media API uses to sign completed-media URLs. Supply through a sensitive TF_VAR or tfvars file excluded from version control."
  type        = string
  sensitive   = true
}

variable "rate_limit_requests_per_five_minutes" {
  description = "Per-IP WAF rate limit over AWS WAF's five-minute evaluation window."
  type        = number
  default     = 2000
}

variable "price_class" {
  description = "CloudFront price class for the educational Stage 1 deployment."
  type        = string
  default     = "PriceClass_100"
}
