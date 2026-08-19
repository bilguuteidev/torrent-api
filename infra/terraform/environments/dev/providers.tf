provider "aws" {
  region = var.aws_region

  default_tags {
    tags = local.required_tags
  }
}

# CloudFront-scoped WAFv2 resources must be managed through us-east-1 even when
# the regional application stack is deployed elsewhere.
provider "aws" {
  alias  = "us_east_1"
  region = var.cloudfront_control_region

  default_tags {
    tags = local.required_tags
  }
}

provider "tls" {}
