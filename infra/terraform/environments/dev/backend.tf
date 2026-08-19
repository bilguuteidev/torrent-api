terraform {
  # Bootstrap the bucket and DynamoDB lock table described in ../../README.md,
  # replace the example names below, uncomment this block, and run:
  # terraform init -migrate-state
  #
  # backend "s3" {
  #   bucket         = "REPLACE_WITH_PRECREATED_STATE_BUCKET"
  #   key            = "torrent-media-platform/dev/terraform.tfstate"
  #   region         = "REPLACE_WITH_AWS_REGION"
  #   encrypt        = true
  #   dynamodb_table = "REPLACE_WITH_PRECREATED_LOCK_TABLE"
  # }
}
