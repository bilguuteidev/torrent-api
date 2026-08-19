output "worker_ids" {
  description = "Stable worker IDs embedded in active stream URLs and database ownership records."
  value       = keys(local.workers)
}

output "service_names" {
  description = "ECS service names keyed by stable worker ID."
  value       = { for id, service in aws_ecs_service.worker : id => service.name }
}

output "volume_ids" {
  description = "Persistent gp3 volume IDs keyed by stable worker ID."
  value       = { for id, volume in aws_ebs_volume.data : id => volume.id }
}

output "target_group_arns" {
  description = "Dedicated target group ARN keyed by stable worker ID."
  value       = { for id, target_group in aws_lb_target_group.worker : id => target_group.arn }
}

output "stream_path_prefixes" {
  description = "Addressed active-stream path prefix keyed by stable worker ID."
  value       = { for id, worker in local.workers : id => "/v1/streams/${id}/" }
}

output "task_role_arn" {
  description = "Least-privilege torrent-worker task role ARN."
  value       = aws_iam_role.task.arn
}

output "ebs_kms_key_arn" {
  description = "KMS key ARN protecting worker hot-tier volumes."
  value       = aws_kms_key.ebs.arn
}
