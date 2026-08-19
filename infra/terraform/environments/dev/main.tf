data "aws_availability_zones" "available" {
  state = "available"
}

data "aws_caller_identity" "current" {}

data "aws_ec2_managed_prefix_list" "cloudfront_origin" {
  name = "com.amazonaws.global.cloudfront.origin-facing"
}

locals {
  availability_zones = slice(data.aws_availability_zones.available.names, 0, 2)
  required_tags = {
    project     = var.project
    environment = var.environment
    managed-by  = var.managed_by
  }
  log_group_names = {
    media_api      = "/ecs/${var.project}-${var.environment}/media-api"
    search_api     = "/ecs/${var.project}-${var.environment}/search-api"
    torrent_worker = "/ecs/${var.project}-${var.environment}/torrent-worker"
  }
  terraform_state_bucket_name = coalesce(
    var.terraform_state_bucket_name,
    "${var.project}-${var.environment}-${data.aws_caller_identity.current.account_id}-tfstate",
  )
  ecs_services = merge(
    {
      media-api  = var.deploy_workloads ? 2 : 0
      search-api = var.deploy_workloads ? 2 : 0
    },
    {
      for index in range(var.worker_count) : "torrent-worker-worker-${index}" => var.deploy_workloads ? 1 : 0
    },
  )
}

module "network" {
  source = "../../modules/network"

  project            = var.project
  environment        = var.environment
  managed_by         = var.managed_by
  vpc_cidr           = var.vpc_cidr
  availability_zones = local.availability_zones
}

module "security" {
  source = "../../modules/security"

  project                          = var.project
  environment                      = var.environment
  managed_by                       = var.managed_by
  vpc_id                           = module.network.vpc_id
  vpc_cidr                         = module.network.vpc_cidr
  cloudfront_origin_prefix_list_id = data.aws_ec2_managed_prefix_list.cloudfront_origin.id
}

module "ecs_cluster" {
  source = "../../modules/ecs-cluster"

  project     = var.project
  environment = var.environment
  managed_by  = var.managed_by
}

module "sqs_jobs" {
  source = "../../modules/sqs-jobs"

  project     = var.project
  environment = var.environment
  managed_by  = var.managed_by
}

module "s3_media" {
  source = "../../modules/s3-media"

  project                 = var.project
  environment             = var.environment
  managed_by              = var.managed_by
  enable_media_versioning = false
}

module "rds_postgresql" {
  source = "../../modules/rds-postgresql"

  project             = var.project
  environment         = var.environment
  managed_by          = var.managed_by
  subnet_ids          = module.network.data_subnet_ids
  security_group_id   = module.security.rds_security_group_id
  deletion_protection = false
  skip_final_snapshot = true
}

module "search_api" {
  source = "../../modules/search-api-service"

  project                = var.project
  environment            = var.environment
  managed_by             = var.managed_by
  ecs_cluster_id         = module.ecs_cluster.cluster_id
  ecs_cluster_name       = module.ecs_cluster.cluster_name
  vpc_id                 = module.network.vpc_id
  subnet_ids             = module.network.app_subnet_ids
  alb_security_group_id  = module.security.search_alb_security_group_id
  task_security_group_id = module.security.search_api_security_group_id
  container_image        = "${module.ecs_cluster.repository_urls["search-api"]}:${var.search_api_image_tag}"
  ecr_repository_arn     = module.ecs_cluster.repository_arns["search-api"]
  log_group_name         = local.log_group_names.search_api
  desired_count          = var.deploy_workloads ? 2 : 0
  minimum_count          = var.deploy_workloads ? 2 : 0
}

module "media_api" {
  source = "../../modules/media-api-service"

  project                = var.project
  environment            = var.environment
  managed_by             = var.managed_by
  ecs_cluster_id         = module.ecs_cluster.cluster_id
  ecs_cluster_name       = module.ecs_cluster.cluster_name
  vpc_id                 = module.network.vpc_id
  public_subnet_ids      = module.network.public_subnet_ids
  app_subnet_ids         = module.network.app_subnet_ids
  alb_security_group_id  = module.security.public_alb_security_group_id
  task_security_group_id = module.security.media_api_security_group_id
  container_image        = "${module.ecs_cluster.repository_urls["media-api"]}:${var.media_api_image_tag}"
  ecr_repository_arn     = module.ecs_cluster.repository_arns["media-api"]
  log_group_name         = local.log_group_names.media_api
  search_api_url         = module.search_api.internal_url
  database_host          = module.rds_postgresql.address
  database_name          = module.rds_postgresql.database_name
  database_secret_arn    = module.rds_postgresql.master_secret_arn
  database_kms_key_arn   = module.rds_postgresql.kms_key_arn
  job_queue_arn          = module.sqs_jobs.queue_arn
  job_queue_url          = module.sqs_jobs.queue_url
  sqs_kms_key_arn        = module.sqs_jobs.kms_key_arn
  desired_count          = var.deploy_workloads ? 2 : 0
  minimum_count          = var.deploy_workloads ? 2 : 0
}

module "torrent_worker" {
  source = "../../modules/torrent-worker-capacity"

  project                          = var.project
  environment                      = var.environment
  managed_by                       = var.managed_by
  ecs_cluster_id                   = module.ecs_cluster.cluster_id
  ecs_cluster_name                 = module.ecs_cluster.cluster_name
  vpc_id                           = module.network.vpc_id
  worker_subnet_ids                = module.network.worker_subnet_ids
  worker_subnet_availability_zones = module.network.worker_subnet_availability_zones
  security_group_id                = module.security.torrent_worker_security_group_id
  public_alb_listener_arn          = module.media_api.listener_arn
  container_image                  = "${module.ecs_cluster.repository_urls["torrent-worker"]}:${var.torrent_worker_image_tag}"
  ecr_repository_arn               = module.ecs_cluster.repository_arns["torrent-worker"]
  log_group_name                   = local.log_group_names.torrent_worker
  worker_count                     = var.worker_count
  desired_count_per_worker         = var.deploy_workloads ? 1 : 0
  instance_type                    = var.worker_instance_type
  ebs_size_gib                     = var.worker_ebs_size_gib
  job_queue_arn                    = module.sqs_jobs.queue_arn
  job_queue_url                    = module.sqs_jobs.queue_url
  sqs_kms_key_arn                  = module.sqs_jobs.kms_key_arn
  media_bucket_arn                 = module.s3_media.media_bucket_arn
  media_bucket_name                = module.s3_media.media_bucket_id
  s3_kms_key_arn                   = module.s3_media.kms_key_arn
  database_host                    = module.rds_postgresql.address
  database_name                    = module.rds_postgresql.database_name
  database_secret_arn              = module.rds_postgresql.master_secret_arn
  database_kms_key_arn             = module.rds_postgresql.kms_key_arn
  stream_token_secret_arn          = module.media_api.stream_token_secret_arn
  stream_token_kms_key_arn         = module.media_api.secrets_kms_key_arn
}

module "cloudfront" {
  source = "../../modules/cloudfront"

  providers = {
    aws = aws.us_east_1
  }

  project                            = var.project
  environment                        = var.environment
  managed_by                         = var.managed_by
  player_bucket_regional_domain_name = module.s3_media.player_bucket_regional_domain_name
  media_bucket_regional_domain_name  = module.s3_media.media_bucket_regional_domain_name
  alb_dns_name                       = module.media_api.alb_dns_name
  cloudfront_public_key_pem          = var.cloudfront_public_key_pem
}

module "observability" {
  source = "../../modules/observability"

  project           = var.project
  environment       = var.environment
  managed_by        = var.managed_by
  log_group_names   = local.log_group_names
  queue_name        = module.sqs_jobs.queue_name
  dlq_name          = module.sqs_jobs.dlq_name
  alb_arn_suffix    = module.media_api.alb_arn_suffix
  rds_instance_id   = module.rds_postgresql.instance_id
  ecs_cluster_name  = module.ecs_cluster.cluster_name
  ecs_services      = local.ecs_services
  worker_volume_ids = module.torrent_worker.volume_ids
}

module "ci_roles" {
  source = "../../modules/ci-roles"

  project                     = var.project
  environment                 = var.environment
  managed_by                  = var.managed_by
  github_owner                = var.github_owner
  github_repository           = var.github_repository
  github_branch               = var.github_branch
  create_oidc_provider        = var.create_github_oidc_provider
  existing_oidc_provider_arn  = var.existing_github_oidc_provider_arn
  ecr_repository_arns         = values(module.ecs_cluster.repository_arns)
  terraform_state_bucket_name = local.terraform_state_bucket_name
  terraform_lock_table_name   = var.terraform_lock_table_name
}
