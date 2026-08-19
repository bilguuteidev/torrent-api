data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}
data "aws_region" "current" {}
data "aws_ssm_parameter" "ecs_ami" {
  name = var.ecs_ami_ssm_parameter
}

locals {
  name = "${var.project}-${var.environment}"
  tags = {
    project     = var.project
    environment = var.environment
    managed-by  = var.managed_by
  }
  workers = {
    for index in range(var.worker_count) : "worker-${index}" => {
      index     = index
      subnet_id = var.worker_subnet_ids[index % length(var.worker_subnet_ids)]
      az        = var.worker_subnet_availability_zones[index % length(var.worker_subnet_availability_zones)]
    }
  }
  log_group_arn = "arn:${data.aws_partition.current.partition}:logs:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:log-group:${var.log_group_name}:*"
}

resource "aws_kms_key" "ebs" {
  description             = "Persistent torrent-worker EBS encryption for ${local.name}"
  deletion_window_in_days = 7
  enable_key_rotation     = true
  tags                    = merge(local.tags, { Name = "${local.name}-worker-ebs" })
}

resource "aws_kms_alias" "ebs" {
  name          = "alias/${local.name}-worker-ebs"
  target_key_id = aws_kms_key.ebs.key_id
}

# gp3 performance does not scale with volume size. Each slot explicitly
# provisions the 1,000 MiB/s per-volume ceiling and 16,000 IOPS; mixed random
# piece writes and Range reads mean measured usable capacity will be lower.
resource "aws_ebs_volume" "data" {
  for_each = local.workers

  availability_zone = each.value.az
  type              = "gp3"
  size              = var.ebs_size_gib
  iops              = var.ebs_iops
  throughput        = var.ebs_throughput_mibps
  encrypted         = true
  kms_key_id        = aws_kms_key.ebs.arn

  tags = merge(local.tags, {
    Name      = "${local.name}-${each.key}-data"
    worker-id = each.key
  })
}

data "aws_iam_policy_document" "ec2_trust" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "instance" {
  name_prefix        = "${local.name}-worker-instance-"
  assume_role_policy = data.aws_iam_policy_document.ec2_trust.json
  tags               = merge(local.tags, { Name = "${local.name}-worker-instance" })
}

data "aws_iam_policy_document" "instance" {
  statement {
    sid    = "ECSContainerInstance"
    effect = "Allow"
    actions = [
      "ecs:DeregisterContainerInstance",
      "ecs:DiscoverPollEndpoint",
      "ecs:Poll",
      "ecs:RegisterContainerInstance",
      "ecs:StartTelemetrySession",
      "ecs:SubmitAttachmentStateChanges",
      "ecs:SubmitContainerStateChange",
      "ecs:SubmitTaskStateChange",
      "ecs:UpdateContainerInstancesState",
    ]
    resources = ["*"]
  }

  statement {
    sid       = "DescribeVolumesAndTags"
    effect    = "Allow"
    actions   = ["ec2:DescribeTags", "ec2:DescribeVolumes"]
    resources = ["*"]
  }

  statement {
    sid     = "AttachStableWorkerVolumes"
    effect  = "Allow"
    actions = ["ec2:AttachVolume"]
    resources = concat(
      [for volume in aws_ebs_volume.data : volume.arn],
      ["arn:${data.aws_partition.current.partition}:ec2:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:instance/*"],
    )
  }

  statement {
    sid       = "PublishWorkerDiskMetric"
    effect    = "Allow"
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"]

    condition {
      test     = "StringEquals"
      variable = "cloudwatch:namespace"
      values   = ["${var.project}/TorrentWorker"]
    }
  }
}

resource "aws_iam_role_policy" "instance" {
  name_prefix = "worker-instance-"
  role        = aws_iam_role.instance.id
  policy      = data.aws_iam_policy_document.instance.json
}

resource "aws_iam_instance_profile" "worker" {
  name_prefix = "${local.name}-worker-"
  role        = aws_iam_role.instance.name
  tags        = merge(local.tags, { Name = "${local.name}-worker" })
}

resource "aws_launch_template" "worker" {
  for_each = local.workers

  name_prefix   = "${local.name}-${each.key}-"
  image_id      = data.aws_ssm_parameter.ecs_ami.value
  instance_type = var.instance_type
  user_data = base64encode(templatefile("${path.module}/templates/worker-user-data.sh.tftpl", {
    cluster_name = var.ecs_cluster_name
    region       = data.aws_region.current.name
    volume_id    = aws_ebs_volume.data[each.key].id
    worker_id    = each.key
    namespace    = "${var.project}/TorrentWorker"
  }))

  iam_instance_profile {
    arn = aws_iam_instance_profile.worker.arn
  }

  # Encrypt the replaceable OS disk with the account's AWS-managed EBS KMS key.
  # The separately managed /data volume below uses the module's rotating CMK.
  block_device_mappings {
    device_name = "/dev/xvda"

    ebs {
      delete_on_termination = true
      encrypted             = true
      volume_size           = 30
      volume_type           = "gp3"
    }
  }

  network_interfaces {
    associate_public_ip_address = true
    delete_on_termination       = true
    device_index                = 0
    security_groups             = [var.security_group_id]
  }

  metadata_options {
    http_endpoint               = "enabled"
    http_protocol_ipv6          = "disabled"
    http_put_response_hop_limit = 2
    http_tokens                 = "required"
    instance_metadata_tags      = "enabled"
  }

  monitoring {
    enabled = true
  }

  tag_specifications {
    resource_type = "instance"
    tags = merge(local.tags, {
      Name      = "${local.name}-${each.key}"
      worker-id = each.key
    })
  }

  tag_specifications {
    resource_type = "volume"
    tags = merge(local.tags, {
      Name      = "${local.name}-${each.key}-root"
      worker-id = each.key
    })
  }

  tags = merge(local.tags, { Name = "${local.name}-${each.key}" })

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_autoscaling_group" "worker" {
  for_each = local.workers

  name_prefix         = "${local.name}-${each.key}-"
  vpc_zone_identifier = [each.value.subnet_id]
  min_size            = 1
  max_size            = 1
  desired_capacity    = 1

  health_check_type         = "EC2"
  health_check_grace_period = 300
  protect_from_scale_in     = false

  launch_template {
    id      = aws_launch_template.worker[each.key].id
    version = "$Latest"
  }

  instance_refresh {
    strategy = "Rolling"
    preferences {
      min_healthy_percentage = 0
      max_healthy_percentage = 100
    }
  }

  dynamic "tag" {
    for_each = merge(local.tags, {
      Name             = "${local.name}-${each.key}"
      worker-id        = each.key
      AmazonECSManaged = "true"
    })
    content {
      key                 = tag.key
      value               = tag.value
      propagate_at_launch = true
    }
  }

}

resource "aws_ecs_capacity_provider" "worker" {
  for_each = local.workers

  name = "${local.name}-${each.key}"

  auto_scaling_group_provider {
    auto_scaling_group_arn         = aws_autoscaling_group.worker[each.key].arn
    managed_draining               = "ENABLED"
    managed_termination_protection = "DISABLED"

    managed_scaling {
      status = "DISABLED"
    }
  }

  tags = merge(local.tags, { Name = "${local.name}-${each.key}" })
}

resource "aws_ecs_cluster_capacity_providers" "this" {
  cluster_name = var.ecs_cluster_name
  capacity_providers = concat(
    ["FARGATE", "FARGATE_SPOT"],
    [for provider in aws_ecs_capacity_provider.worker : provider.name],
  )

  default_capacity_provider_strategy {
    capacity_provider = "FARGATE"
    weight            = 1
  }
}

data "aws_iam_policy_document" "task_trust" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "execution" {
  name_prefix        = "${local.name}-worker-execution-"
  assume_role_policy = data.aws_iam_policy_document.task_trust.json
  tags               = merge(local.tags, { Name = "${local.name}-worker-execution" })
}

data "aws_iam_policy_document" "execution" {
  statement {
    sid       = "ECRAuthorization"
    effect    = "Allow"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    sid    = "PullWorkerImage"
    effect = "Allow"
    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:BatchGetImage",
      "ecr:GetDownloadUrlForLayer",
    ]
    resources = [var.ecr_repository_arn]
  }

  statement {
    sid    = "WriteContainerLogs"
    effect = "Allow"
    actions = [
      "logs:CreateLogStream",
      "logs:PutLogEvents",
    ]
    resources = [local.log_group_arn]
  }

  statement {
    sid       = "InjectWorkerSecrets"
    effect    = "Allow"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [var.database_secret_arn, var.stream_token_secret_arn]
  }

  statement {
    sid       = "DecryptInjectedSecrets"
    effect    = "Allow"
    actions   = ["kms:Decrypt"]
    resources = [var.database_kms_key_arn, var.stream_token_kms_key_arn]
  }
}

resource "aws_iam_role_policy" "execution" {
  name_prefix = "execution-"
  role        = aws_iam_role.execution.id
  policy      = data.aws_iam_policy_document.execution.json
}

resource "aws_iam_role" "task" {
  name_prefix        = "${local.name}-worker-task-"
  assume_role_policy = data.aws_iam_policy_document.task_trust.json
  tags               = merge(local.tags, { Name = "${local.name}-worker-task" })
}

data "aws_iam_policy_document" "task" {
  statement {
    sid    = "ConsumeDownloadJobs"
    effect = "Allow"
    actions = [
      "sqs:ChangeMessageVisibility",
      "sqs:DeleteMessage",
      "sqs:GetQueueAttributes",
      "sqs:GetQueueUrl",
      "sqs:ReceiveMessage",
    ]
    resources = [var.job_queue_arn]
  }

  statement {
    sid    = "ListCompletedMedia"
    effect = "Allow"
    actions = [
      "s3:GetBucketLocation",
      "s3:ListBucket",
      "s3:ListBucketMultipartUploads",
    ]
    resources = [var.media_bucket_arn]

    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["media/*", "probe/*", "resume/*", "transcodes/*"]
    }
  }

  statement {
    sid    = "PromoteCompletedAuthorizedAssets"
    effect = "Allow"
    actions = [
      "s3:AbortMultipartUpload",
      "s3:GetObject",
      "s3:ListMultipartUploadParts",
      "s3:PutObject",
    ]
    resources = [
      "${var.media_bucket_arn}/media/*",
      "${var.media_bucket_arn}/probe/*",
      "${var.media_bucket_arn}/resume/*",
      "${var.media_bucket_arn}/transcodes/*",
    ]
  }

  statement {
    sid       = "ReadWorkerSecrets"
    effect    = "Allow"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [var.database_secret_arn, var.stream_token_secret_arn]
  }

  statement {
    sid       = "UseEncryptedServiceData"
    effect    = "Allow"
    actions   = ["kms:Decrypt", "kms:Encrypt", "kms:GenerateDataKey", "kms:ReEncrypt*"]
    resources = [var.sqs_kms_key_arn, var.s3_kms_key_arn, var.database_kms_key_arn, var.stream_token_kms_key_arn]
  }
}

resource "aws_iam_role_policy" "task" {
  name_prefix = "worker-application-"
  role        = aws_iam_role.task.id
  policy      = data.aws_iam_policy_document.task.json
}

resource "aws_lb_target_group" "worker" {
  for_each = local.workers

  name_prefix = "w${each.value.index}-"
  port        = 8002
  protocol    = "HTTP"
  target_type = "instance"
  vpc_id      = var.vpc_id

  deregistration_delay = 30

  health_check {
    enabled             = true
    path                = var.health_check_path
    port                = "traffic-port"
    protocol            = "HTTP"
    matcher             = "200-399"
    healthy_threshold   = 2
    unhealthy_threshold = 3
    interval            = 30
    timeout             = 5
  }

  tags = merge(local.tags, { Name = "${local.name}-${each.key}", worker-id = each.key })

  lifecycle {
    create_before_destroy = true
  }
}

# A signed active-stream URL contains the stable worker ID in its path. Each
# higher-priority rule routes only that prefix to the single target group owned
# by the corresponding worker slot; requests can never spill to another worker.
resource "aws_lb_listener_rule" "worker" {
  for_each = local.workers

  listener_arn = var.public_alb_listener_arn
  priority     = 10 + each.value.index

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.worker[each.key].arn
  }

  condition {
    path_pattern {
      values = ["/v1/streams/${each.key}/*"]
    }
  }

  tags = merge(local.tags, { Name = "${local.name}-${each.key}-stream", worker-id = each.key })
}

resource "aws_ecs_task_definition" "worker" {
  for_each = local.workers

  family                   = "${local.name}-${each.key}"
  requires_compatibilities = ["EC2"]
  network_mode             = "host"
  cpu                      = 4096
  memory                   = 8192
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn

  volume {
    name      = "worker-data"
    host_path = "/data"
  }

  container_definitions = jsonencode([{
    name      = "torrent-worker"
    image     = var.container_image
    essential = true
    user      = "1000:1000"
    portMappings = [{
      name          = "http"
      containerPort = 8002
      hostPort      = 8002
      protocol      = "tcp"
    }]
    mountPoints = [{
      sourceVolume  = "worker-data"
      containerPath = "/data"
      readOnly      = false
    }]
    environment = [
      { name = "PORT", value = "8002" },
      { name = "WORKER_ID", value = each.key },
      { name = "WORKER_DATA_PATH", value = "/data" },
      { name = "PEER_PORT", value = tostring(var.peer_port) },
      { name = "DATABASE_HOST", value = var.database_host },
      { name = "DATABASE_PORT", value = "5432" },
      { name = "DATABASE_NAME", value = var.database_name },
      { name = "SQS_JOB_QUEUE_URL", value = var.job_queue_url },
      { name = "MEDIA_BUCKET", value = var.media_bucket_name },
    ]
    secrets = [
      { name = "DATABASE_USERNAME", valueFrom = "${var.database_secret_arn}:username::" },
      { name = "DATABASE_PASSWORD", valueFrom = "${var.database_secret_arn}:password::" },
      { name = "STREAM_TOKEN_SIGNING_SECRET", valueFrom = var.stream_token_secret_arn },
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = var.log_group_name
        awslogs-region        = data.aws_region.current.name
        awslogs-stream-prefix = each.key
      }
    }
  }])

  tags = merge(local.tags, { Name = "${local.name}-${each.key}", worker-id = each.key })
}

resource "aws_ecs_service" "worker" {
  for_each = local.workers

  name            = "torrent-worker-${each.key}"
  cluster         = var.ecs_cluster_id
  task_definition = aws_ecs_task_definition.worker[each.key].arn
  desired_count   = var.desired_count_per_worker

  deployment_minimum_healthy_percent = 0
  deployment_maximum_percent         = 100
  health_check_grace_period_seconds  = 300
  enable_ecs_managed_tags            = true
  propagate_tags                     = "SERVICE"

  capacity_provider_strategy {
    capacity_provider = aws_ecs_capacity_provider.worker[each.key].name
    weight            = 1
  }

  placement_constraints {
    type       = "memberOf"
    expression = "attribute:worker-id == ${each.key}"
  }

  placement_constraints {
    type = "distinctInstance"
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.worker[each.key].arn
    container_name   = "torrent-worker"
    container_port   = 8002
  }

  tags = merge(local.tags, { Name = "torrent-worker-${each.key}", worker-id = each.key })

  depends_on = [
    aws_ecs_cluster_capacity_providers.this,
    aws_lb_listener_rule.worker,
  ]
}
