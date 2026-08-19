output "instance_id" {
  description = "RDS instance identifier used by CloudWatch alarms."
  value       = aws_db_instance.this.identifier
}

output "endpoint" {
  description = "PostgreSQL host and port."
  value       = aws_db_instance.this.endpoint
}

output "address" {
  description = "PostgreSQL hostname."
  value       = aws_db_instance.this.address
}

output "port" {
  description = "PostgreSQL port."
  value       = aws_db_instance.this.port
}

output "database_name" {
  description = "Initial database name."
  value       = aws_db_instance.this.db_name
}

output "master_secret_arn" {
  description = "AWS-managed Secrets Manager secret containing database credentials."
  value       = aws_db_instance.this.master_user_secret[0].secret_arn
  sensitive   = true
}

output "kms_key_arn" {
  description = "KMS key used by RDS and its managed master-user secret."
  value       = aws_kms_key.rds.arn
}
