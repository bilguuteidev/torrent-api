output "distribution_id" {
  description = "CloudFront distribution identifier."
  value       = aws_cloudfront_distribution.this.id
}

output "distribution_arn" {
  description = "CloudFront distribution ARN."
  value       = aws_cloudfront_distribution.this.arn
}

output "distribution_domain_name" {
  description = "CloudFront hostname for the player, API, and media delivery."
  value       = aws_cloudfront_distribution.this.domain_name
}

output "media_key_group_id" {
  description = "CloudFront trusted key group ID used for completed-media signed URLs."
  value       = aws_cloudfront_key_group.media_signing.id
}
