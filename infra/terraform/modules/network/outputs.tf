output "vpc_id" {
  description = "VPC identifier."
  value       = aws_vpc.this.id
}

output "vpc_cidr" {
  description = "VPC IPv4 CIDR."
  value       = aws_vpc.this.cidr_block
}

output "public_subnet_ids" {
  description = "Public subnet identifiers for internet-facing load balancers and NAT gateways."
  value       = aws_subnet.public[*].id
}

output "app_subnet_ids" {
  description = "Private application subnet identifiers."
  value       = aws_subnet.app[*].id
}

output "data_subnet_ids" {
  description = "Private data subnet identifiers."
  value       = aws_subnet.data[*].id
}

output "worker_subnet_ids" {
  description = "Controlled P2P worker subnet identifiers."
  value       = aws_subnet.worker[*].id
}

output "worker_subnet_availability_zones" {
  description = "Availability Zone for each controlled P2P worker subnet."
  value       = aws_subnet.worker[*].availability_zone
}

output "s3_vpc_endpoint_id" {
  description = "S3 gateway endpoint identifier."
  value       = aws_vpc_endpoint.s3.id
}
