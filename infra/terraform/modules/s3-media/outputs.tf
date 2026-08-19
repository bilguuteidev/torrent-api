output "media_bucket_id" {
  description = "Private completed-media bucket name."
  value       = aws_s3_bucket.media.id
}

output "media_bucket_arn" {
  description = "Private completed-media bucket ARN."
  value       = aws_s3_bucket.media.arn
}

output "media_bucket_regional_domain_name" {
  description = "Regional S3 domain used by CloudFront OAC."
  value       = aws_s3_bucket.media.bucket_regional_domain_name
}

output "player_bucket_id" {
  description = "Private static-player bucket name."
  value       = aws_s3_bucket.player.id
}

output "player_bucket_arn" {
  description = "Private static-player bucket ARN."
  value       = aws_s3_bucket.player.arn
}

output "player_bucket_regional_domain_name" {
  description = "Regional S3 domain used by CloudFront OAC."
  value       = aws_s3_bucket.player.bucket_regional_domain_name
}

output "kms_key_arn" {
  description = "KMS key ARN used for both private buckets."
  value       = aws_kms_key.storage.arn
}
