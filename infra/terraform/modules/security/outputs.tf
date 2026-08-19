output "public_alb_security_group_id" {
  description = "Security group for the public CloudFront origin ALB."
  value       = aws_security_group.public_alb.id
}

output "media_api_security_group_id" {
  description = "Security group for Media API tasks."
  value       = aws_security_group.media_api.id
}

output "search_alb_security_group_id" {
  description = "Security group for the internal Search API ALB."
  value       = aws_security_group.search_alb.id
}

output "search_api_security_group_id" {
  description = "Security group for Search API tasks."
  value       = aws_security_group.search_api.id
}

output "torrent_worker_security_group_id" {
  description = "Security group for torrent worker EC2 instances."
  value       = aws_security_group.torrent_worker.id
}

output "rds_security_group_id" {
  description = "Security group for private PostgreSQL."
  value       = aws_security_group.rds.id
}
