locals {
  name = "${var.project}-${var.environment}"
  tags = {
    project     = var.project
    environment = var.environment
    managed-by  = var.managed_by
  }
}

resource "aws_security_group" "public_alb" {
  name_prefix = "${local.name}-public-alb-"
  description = "CloudFront-origin traffic to the public ALB"
  vpc_id      = var.vpc_id

  tags = merge(local.tags, { Name = "${local.name}-public-alb" })

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_security_group" "media_api" {
  name_prefix = "${local.name}-media-api-"
  description = "Media API Fargate tasks"
  vpc_id      = var.vpc_id

  tags = merge(local.tags, { Name = "${local.name}-media-api" })

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_security_group" "search_alb" {
  name_prefix = "${local.name}-search-alb-"
  description = "Internal Search API load balancer"
  vpc_id      = var.vpc_id

  tags = merge(local.tags, { Name = "${local.name}-search-alb" })

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_security_group" "search_api" {
  name_prefix = "${local.name}-search-api-"
  description = "Search API Fargate tasks"
  vpc_id      = var.vpc_id

  tags = merge(local.tags, { Name = "${local.name}-search-api" })

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_security_group" "torrent_worker" {
  name_prefix = "${local.name}-torrent-worker-"
  description = "Stateful torrent worker instances and host-network tasks"
  vpc_id      = var.vpc_id

  tags = merge(local.tags, { Name = "${local.name}-torrent-worker" })

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_security_group" "rds" {
  name_prefix = "${local.name}-rds-"
  description = "Private PostgreSQL access from explicit application security groups"
  vpc_id      = var.vpc_id

  tags = merge(local.tags, { Name = "${local.name}-rds" })

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_ingress_rule" "cloudfront_to_alb" {
  security_group_id = aws_security_group.public_alb.id
  description       = "CloudFront origin-facing network only"
  from_port         = 80
  to_port           = 80
  ip_protocol       = "tcp"
  prefix_list_id    = var.cloudfront_origin_prefix_list_id
  tags              = local.tags
}

resource "aws_vpc_security_group_egress_rule" "alb_to_media" {
  security_group_id            = aws_security_group.public_alb.id
  description                  = "Public ALB to Media API"
  from_port                    = 8000
  to_port                      = 8000
  ip_protocol                  = "tcp"
  referenced_security_group_id = aws_security_group.media_api.id
  tags                         = local.tags
}

resource "aws_vpc_security_group_egress_rule" "alb_to_worker" {
  security_group_id            = aws_security_group.public_alb.id
  description                  = "Public ALB to addressed torrent worker"
  from_port                    = 8002
  to_port                      = 8002
  ip_protocol                  = "tcp"
  referenced_security_group_id = aws_security_group.torrent_worker.id
  tags                         = local.tags
}

resource "aws_vpc_security_group_ingress_rule" "alb_to_media" {
  security_group_id            = aws_security_group.media_api.id
  description                  = "Public ALB to Media API"
  from_port                    = 8000
  to_port                      = 8000
  ip_protocol                  = "tcp"
  referenced_security_group_id = aws_security_group.public_alb.id
  tags                         = local.tags
}

resource "aws_vpc_security_group_ingress_rule" "media_to_search_alb" {
  security_group_id            = aws_security_group.search_alb.id
  description                  = "Media API to internal Search API load balancer"
  from_port                    = 80
  to_port                      = 80
  ip_protocol                  = "tcp"
  referenced_security_group_id = aws_security_group.media_api.id
  tags                         = local.tags
}

resource "aws_vpc_security_group_egress_rule" "media_to_search_alb" {
  security_group_id            = aws_security_group.media_api.id
  description                  = "Media API to internal Search API load balancer"
  from_port                    = 80
  to_port                      = 80
  ip_protocol                  = "tcp"
  referenced_security_group_id = aws_security_group.search_alb.id
  tags                         = local.tags
}

resource "aws_vpc_security_group_egress_rule" "search_alb_to_search" {
  security_group_id            = aws_security_group.search_alb.id
  description                  = "Internal load balancer to Search API"
  from_port                    = 8001
  to_port                      = 8001
  ip_protocol                  = "tcp"
  referenced_security_group_id = aws_security_group.search_api.id
  tags                         = local.tags
}

resource "aws_vpc_security_group_ingress_rule" "search_alb_to_search" {
  security_group_id            = aws_security_group.search_api.id
  description                  = "Internal load balancer to Search API"
  from_port                    = 8001
  to_port                      = 8001
  ip_protocol                  = "tcp"
  referenced_security_group_id = aws_security_group.search_alb.id
  tags                         = local.tags
}

resource "aws_vpc_security_group_ingress_rule" "alb_to_worker" {
  security_group_id            = aws_security_group.torrent_worker.id
  description                  = "Public ALB to addressed active stream target"
  from_port                    = 8002
  to_port                      = 8002
  ip_protocol                  = "tcp"
  referenced_security_group_id = aws_security_group.public_alb.id
  tags                         = local.tags
}

resource "aws_vpc_security_group_ingress_rule" "worker_peer_tcp" {
  security_group_id = aws_security_group.torrent_worker.id
  description       = "Inbound BitTorrent peer TCP port"
  from_port         = var.peer_port
  to_port           = var.peer_port
  ip_protocol       = "tcp"
  cidr_ipv4         = "0.0.0.0/0"
  tags              = local.tags
}

resource "aws_vpc_security_group_ingress_rule" "worker_peer_udp" {
  security_group_id = aws_security_group.torrent_worker.id
  description       = "Inbound BitTorrent peer UDP and DHT port"
  from_port         = var.peer_port
  to_port           = var.peer_port
  ip_protocol       = "udp"
  cidr_ipv4         = "0.0.0.0/0"
  tags              = local.tags
}

resource "aws_vpc_security_group_ingress_rule" "media_to_rds" {
  security_group_id            = aws_security_group.rds.id
  description                  = "Media API to PostgreSQL"
  from_port                    = 5432
  to_port                      = 5432
  ip_protocol                  = "tcp"
  referenced_security_group_id = aws_security_group.media_api.id
  tags                         = local.tags
}

resource "aws_vpc_security_group_ingress_rule" "worker_to_rds" {
  security_group_id            = aws_security_group.rds.id
  description                  = "Torrent workers to PostgreSQL"
  from_port                    = 5432
  to_port                      = 5432
  ip_protocol                  = "tcp"
  referenced_security_group_id = aws_security_group.torrent_worker.id
  tags                         = local.tags
}

resource "aws_vpc_security_group_egress_rule" "media_to_rds" {
  security_group_id            = aws_security_group.media_api.id
  description                  = "Media API to PostgreSQL"
  from_port                    = 5432
  to_port                      = 5432
  ip_protocol                  = "tcp"
  referenced_security_group_id = aws_security_group.rds.id
  tags                         = local.tags
}

resource "aws_vpc_security_group_egress_rule" "worker_to_rds" {
  security_group_id            = aws_security_group.torrent_worker.id
  description                  = "Torrent workers to PostgreSQL"
  from_port                    = 5432
  to_port                      = 5432
  ip_protocol                  = "tcp"
  referenced_security_group_id = aws_security_group.rds.id
  tags                         = local.tags
}

resource "aws_vpc_security_group_egress_rule" "https" {
  for_each = {
    media  = aws_security_group.media_api.id
    search = aws_security_group.search_api.id
    worker = aws_security_group.torrent_worker.id
  }

  security_group_id = each.value
  description       = "HTTPS to AWS APIs and approved external providers through controlled egress"
  from_port         = 443
  to_port           = 443
  ip_protocol       = "tcp"
  cidr_ipv4         = "0.0.0.0/0"
  tags              = local.tags
}

resource "aws_vpc_security_group_egress_rule" "worker_tracker_http" {
  security_group_id = aws_security_group.torrent_worker.id
  description       = "HTTP tracker egress"
  from_port         = 80
  to_port           = 80
  ip_protocol       = "tcp"
  cidr_ipv4         = "0.0.0.0/0"
  tags              = local.tags
}

resource "aws_vpc_security_group_egress_rule" "worker_peer_tcp" {
  security_group_id = aws_security_group.torrent_worker.id
  description       = "Outbound connections to unprivileged peer TCP ports"
  from_port         = 1024
  to_port           = 65535
  ip_protocol       = "tcp"
  cidr_ipv4         = "0.0.0.0/0"
  tags              = local.tags
}

resource "aws_vpc_security_group_egress_rule" "worker_peer_udp" {
  security_group_id = aws_security_group.torrent_worker.id
  description       = "Outbound connections to unprivileged peer UDP and DHT ports"
  from_port         = 1024
  to_port           = 65535
  ip_protocol       = "udp"
  cidr_ipv4         = "0.0.0.0/0"
  tags              = local.tags
}

resource "aws_vpc_security_group_egress_rule" "dns_udp" {
  for_each = {
    media  = aws_security_group.media_api.id
    search = aws_security_group.search_api.id
    worker = aws_security_group.torrent_worker.id
  }

  security_group_id = each.value
  description       = "DNS to the VPC resolver"
  from_port         = 53
  to_port           = 53
  ip_protocol       = "udp"
  cidr_ipv4         = var.vpc_cidr
  tags              = local.tags
}

resource "aws_vpc_security_group_egress_rule" "dns_tcp" {
  for_each = {
    media  = aws_security_group.media_api.id
    search = aws_security_group.search_api.id
    worker = aws_security_group.torrent_worker.id
  }

  security_group_id = each.value
  description       = "TCP DNS fallback to the VPC resolver"
  from_port         = 53
  to_port           = 53
  ip_protocol       = "tcp"
  cidr_ipv4         = var.vpc_cidr
  tags              = local.tags
}
