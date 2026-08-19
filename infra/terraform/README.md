# Stage 1 AWS Terraform

This directory implements the production-shaped educational topology from
`SYSTEM_DESIGN.md` section 22. It uses Terraform 1.9 or newer and AWS provider
v5. It creates ECS/Fargate for the stateless APIs and ECS on EC2 for the
stateful torrent workers; EKS is deliberately not used because it adds control
plane and operational overhead without solving a Stage 1 scheduling need.

Use this platform only with public-domain, openly licensed, or otherwise
authorized media.

## Layout

Reusable modules live under `modules/`:

- `network`: two-AZ VPC, public/NAT, private application, isolated data, and
  controlled P2P worker subnets, plus an S3 gateway endpoint.
- `security`: security-group-reference paths between CloudFront/ALB, Media API,
  the internal Search API ALB, workers, and RDS. CIDRs are used only for public
  peer/HTTPS traffic and VPC DNS where an SG reference cannot express the path.
- `ecs-cluster`: ECS cluster and immutable, scan-on-push ECR repositories.
- `media-api-service`: public-origin ALB, Media API Fargate service, autoscaling,
  application secret containers, and the Media API task/execution roles.
- `search-api-service`: internal-only ALB, Search API Fargate service,
  autoscaling, and a task role with no S3 or SQS access.
- `torrent-worker-capacity`: stable EC2 worker slots, persistent gp3 volumes,
  ECS capacity providers/services, worker-addressed ALB routing, and worker IAM.
- `rds-postgresql`: private encrypted PostgreSQL 16 Multi-AZ and an AWS-managed
  Secrets Manager master credential.
- `sqs-jobs`: KMS-encrypted job queue and DLQ with bounded redrive.
- `s3-media`: private KMS-encrypted player and completed-media buckets.
- `cloudfront`: S3 OAC, completed-media signed URLs, uncached ALB traffic, and
  CloudFront-scoped AWS WAF managed/rate rules.
- `observability`: KMS-encrypted log groups and the required CloudWatch alarms.
- `ci-roles`: GitHub Actions OIDC and a short-lived deployment role; no access
  keys are created.

`environments/dev/` composes those modules. No module introduces Redis,
ElastiCache, EFS, Kafka, EKS, or an application datastore other than RDS
PostgreSQL. DynamoDB is used only for Terraform's remote-state lock, as required
by the backend design; the application cannot access it.

## Remote-state bootstrap

Terraform cannot create the bucket in which it will store its own initial
state. Before the first `terraform init`, an AWS administrator must create:

1. a private, versioned S3 state bucket with encryption and public access
   blocked; and
2. a DynamoDB table whose partition key is a string named `LockID`, with
   point-in-time recovery enabled.

Choose the names through `terraform_state_bucket_name` and
`terraform_lock_table_name`. Tag both bootstrap resources with `project`,
`environment`, and `managed-by`. A representative AWS CLI bootstrap sequence is
shown below; keep the names and region in shell variables rather than editing
account IDs or ARNs into Terraform:

```bash
export TF_BOOTSTRAP_REGION="ap-northeast-1"
export TF_STATE_BUCKET="your-globally-unique-state-bucket"
export TF_LOCK_TABLE="torrent-media-platform-terraform-locks"

aws s3api create-bucket \
  --bucket "$TF_STATE_BUCKET" \
  --region "$TF_BOOTSTRAP_REGION" \
  --create-bucket-configuration LocationConstraint="$TF_BOOTSTRAP_REGION"
aws s3api put-public-access-block \
  --bucket "$TF_STATE_BUCKET" \
  --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-versioning \
  --bucket "$TF_STATE_BUCKET" \
  --versioning-configuration Status=Enabled
aws s3api put-bucket-encryption \
  --bucket "$TF_STATE_BUCKET" \
  --server-side-encryption-configuration \
  '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'
aws s3api put-bucket-tagging \
  --bucket "$TF_STATE_BUCKET" \
  --tagging 'TagSet=[{Key=project,Value=torrent-media-platform},{Key=environment,Value=dev},{Key=managed-by,Value=manual-bootstrap}]'

aws dynamodb create-table \
  --region "$TF_BOOTSTRAP_REGION" \
  --table-name "$TF_LOCK_TABLE" \
  --attribute-definitions AttributeName=LockID,AttributeType=S \
  --key-schema AttributeName=LockID,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST \
  --sse-specification Enabled=true \
  --tags Key=project,Value=torrent-media-platform Key=environment,Value=dev Key=managed-by,Value=manual-bootstrap
aws dynamodb update-continuous-backups \
  --region "$TF_BOOTSTRAP_REGION" \
  --table-name "$TF_LOCK_TABLE" \
  --point-in-time-recovery-specification PointInTimeRecoveryEnabled=true
```

For `us-east-1`, omit `--create-bucket-configuration` from the S3 create call.
Then edit only the commented backend block in
`environments/dev/backend.tf`, replace its three placeholders, uncomment it,
and run `terraform init -migrate-state`. Backend blocks cannot consume normal
Terraform variables.

## Required inputs

Copy `environments/dev/terraform.tfvars.example` to a gitignored file outside
the repository or supply values through `TF_VAR_...`. The two inputs without
defaults are:

- `github_owner`; and
- `cloudfront_public_key_pem`, the public half of an RSA key used for completed
  media signed URLs.

Generate the signing pair in an approved secret-handling environment. The
private key must never appear in a `.tfvars` file or Terraform state. After the
first apply, put it into the secret ARN emitted as
`cloudfront_signing_key_secret_arn`. Media API uses that private key to sign
completed S3/CloudFront URLs; CloudFront stores only the public half.

Review these defaults before any non-development deployment:

- region and subnet CIDRs;
- RDS deletion protection, final snapshot, class, and backup retention;
- worker count, `c6in.4xlarge` instance type, and 1 TiB gp3 volume size;
- WAF rate limit and CloudFront price class;
- log retention and alarm thresholds; and
- GitHub repository/branch trust and the CI permissions boundary.

## Apply order

Do not run `apply` until a reviewed plan is approved. The expected deployment
sequence is:

1. Bootstrap remote state, uncomment the backend, and run `terraform init`.
2. Set `deploy_workloads = false`, run `terraform plan`, review it, and apply the
   infrastructure. ECS services exist at zero desired tasks, while RDS, ECR,
   secret containers, networking, storage, and worker capacity are prepared.
3. Push immutable `media-api`, `search-api`, and `torrent-worker` images to the
   emitted ECR repositories. Replace the bootstrap tags with the pushed tags or,
   preferably, digest-qualified image values before enabling workloads.
4. Populate the TMDB bearer-token, active stream-token, and CloudFront private
   signing-key secret containers using Secrets Manager `PutSecretValue`. Do not
   supply their values to Terraform. RDS creates and maintains its own database
   credential secret.
5. Run `migrations/0001_init.sql` as a controlled deployment step from inside
   the VPC (for example, a reviewed one-off Fargate migration task). Terraform
   intentionally does not apply application schema migrations.
6. Upload the built static player files to the private player bucket. Do not
   upload active or incomplete torrent payloads to either S3 bucket.
7. Set `deploy_workloads = true`, plan again, and apply to run two Media API
   tasks, two Search API tasks, and exactly one task in every worker slot.
8. Run catalog/playback/Range smoke tests through the CloudFront hostname.
   Direct ALB access is restricted to the AWS-managed CloudFront origin-facing
   prefix list.

The first full apply can take substantial time because RDS Multi-AZ, NAT
gateways, CloudFront, EC2 capacity, and WAF are real billable resources. Destroy
or scale down a disposable environment intentionally; do not remove an active
worker volume until its leases, pins, and resume data have been reconciled.

## Worker-addressed active streams

Worker ownership is represented by stable IDs (`worker-0`, `worker-1`). A
signed active URL uses this form:

```text
/v1/streams/worker-0/{playback-and-asset-token-data}
```

For every `worker_count` index, the worker module creates all of the following
as one unit:

- a dedicated target group;
- an ALB rule with a higher priority than the general `/v1/*` Media API rule;
- an ECS service constrained to an EC2 instance carrying that `worker-id`;
- a one-instance ASG and ECS capacity provider; and
- a persistent, worker-owned encrypted gp3 volume.

Increasing `worker_count` therefore adds the required routing rule at the same
time as the worker. Never add a worker service manually without its path rule,
target group, stable database `worker_id`, and volume. Media API must mint the
URL only after reading the current owner from PostgreSQL; a moved lease makes an
old URL fail closed.

CloudFront sends all `/v1/*` traffic to the ALB under a zero-TTL cache policy and
overrides `Cache-Control` to `no-store`. This includes active Range streams,
whose available bytes change while downloading. `/media/*` and `/transcodes/*`
use the private S3 origin, OAC, a trusted signing key group, and edge caching;
only complete, verified assets belong there.

## Worker instance and storage choice

The development default is `c6in.4xlarge`, selected for network rather than CPU.
It is an x86 network-optimized instance advertised with up to 50 Gbit/s network
and 25 Gbit/s EBS bandwidth, leaving headroom above the rough 8 Gbit/s planning
load for 1,000 simultaneous 1080p streams. This is a planning choice, not a
measured capacity claim; seeking, peer traffic, packet rate, and
baseline-versus-burst behavior must be load tested before changing limits.

Each worker volume explicitly requests 16,000 IOPS and 1,000 MiB/s throughput.
gp3 throughput does not increase with volume size, and 1,000 MiB/s is the
per-volume ceiling. Mixed out-of-order writes and random Range reads make EBS
the likely first binding constraint before the nominal NIC ceiling. The worker
bootstrap attaches the same pre-created volume to a replacement instance,
mounts it before ECS registration, and publishes free-space telemetry.

One ECS worker service has desired count zero or one, a `distinctInstance`
constraint, a worker-specific placement attribute, host networking, and a
one-instance ASG. The container definition runs one application container as a
non-root UID. The image entrypoint must itself start exactly one application
process; Terraform cannot inspect or enforce an image's internal process model.

## Manual and external steps

Terraform intentionally cannot complete these tasks:

- create its prerequisite state bucket/table;
- provide TMDB, active-stream, or CloudFront private signing secrets;
- build/push application images or upload player files;
- apply PostgreSQL schema migrations;
- configure a custom domain, ACM certificate, DNS records, Cognito/external
  identity provider, or application-level playback authorization;
- make the application emit all domain metrics/traces beyond the provisioned
  log groups, Container Insights, EBS free-space publisher, and AWS metrics; or
- prove the worker's real stream capacity without application load tests.

If the AWS account already has the GitHub Actions OIDC provider, set
`create_github_oidc_provider = false` and provide
`existing_github_oidc_provider_arn`; an account can have only one provider for
the same issuer. The CI role is branch-bound and uses web identity sessions. No
IAM user or long-lived access key is created.

## Validation

Formatting and validation do not create AWS resources:

```bash
cd infra/terraform
terraform fmt -recursive -check

for directory in modules/* environments/dev; do
  terraform -chdir="$directory" init -backend=false
  terraform -chdir="$directory" validate
done
```

Run `terraform plan` only with valid AWS credentials and real input values.
Never run `terraform apply` as part of validation.
