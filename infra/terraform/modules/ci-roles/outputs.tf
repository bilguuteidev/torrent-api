output "github_actions_role_arn" {
  description = "Short-lived GitHub Actions deployment role ARN."
  value       = aws_iam_role.github.arn
}

output "github_oidc_provider_arn" {
  description = "GitHub Actions OIDC provider ARN."
  value       = local.oidc_provider_arn
}
