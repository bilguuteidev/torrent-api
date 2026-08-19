output "cloudfront_domain_name" {
  description = "Public player, API, and completed-media edge hostname."
  value       = module.cloudfront.distribution_domain_name
}

output "media_bucket_name" {
  description = "Private bucket for completed authorized media only."
  value       = module.s3_media.media_bucket_id
}

output "player_bucket_name" {
  description = "Private static-player bucket."
  value       = module.s3_media.player_bucket_id
}

output "ecr_repository_urls" {
  description = "ECR repositories for immutable component images."
  value       = module.ecs_cluster.repository_urls
}

output "github_actions_role_arn" {
  description = "OIDC-assumable GitHub Actions deployment role."
  value       = module.ci_roles.github_actions_role_arn
}

output "worker_stream_path_prefixes" {
  description = "Worker-addressed active-stream path prefixes."
  value       = module.torrent_worker.stream_path_prefixes
}

output "tmdb_secret_arn" {
  description = "Secret container that must be populated manually with the TMDB bearer token."
  value       = module.media_api.tmdb_secret_arn
}

output "stream_token_secret_arn" {
  description = "Secret container that must be populated manually with the active-stream signing secret."
  value       = module.media_api.stream_token_secret_arn
}

output "cloudfront_signing_key_secret_arn" {
  description = "Secret container that must be populated manually with the private key matching cloudfront_public_key_pem."
  value       = module.media_api.cloudfront_signing_key_secret_arn
}
