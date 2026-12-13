#!/usr/bin/env bash
# Creates in moto what the LocalStack init script creates: Cognito, SNS/SQS/DLQ, S3. The gateway is
# Envoy (infra/gateway), not API Gateway. moto keeps its state in memory, so this runs on every start.
set -euo pipefail

POOL_NAME=growpath
CLIENT_ID=growpathclient
POOL_ID=us-east-1_growpath
TEST_USER=check@growpath.test
TEST_PASSWORD='Passw0rd!Check'
EXPERT_USER=expert@growpath.test
EXPERT_PASSWORD='Passw0rd!Expert'
ADMIN_USER=admin@growpath.test
ADMIN_PASSWORD=${ROOT_ADMIN_PASSWORD:-}
USER_GROUP=users
EXPERT_GROUP=experts
ADMIN_GROUP=admins
CLIENT_ORIGINS='["http://127.0.0.1:5173","http://127.0.0.1:4173","http://localhost:5173","http://localhost:4173"]'
FRONTEND_BUCKET=growpath-frontend

awslocal() { aws --no-cli-pager "$@"; }

existing=$(awslocal cognito-idp list-user-pools --max-results 20 \
  --query "UserPools[?Name=='${POOL_NAME}'].Id|[0]" --output text)
if [ "$existing" != None ]; then
  echo "already provisioned: pool=${existing}"
  echo -n "$existing" > /provisioned/pool_id
  exit 0
fi

. /etc/growpath/provision/cognito.sh
. /etc/growpath/provision/messaging-storage.sh

# The built SPA is uploaded here; the gateway serves it, so the browser sees a single origin.
awslocal s3api create-bucket --bucket "$FRONTEND_BUCKET" >/dev/null
awslocal s3api put-bucket-policy --bucket "$FRONTEND_BUCKET" --policy "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Sid\":\"PublicReadObjects\",\"Effect\":\"Allow\",\"Principal\":\"*\",\"Action\":\"s3:GetObject\",\"Resource\":\"arn:aws:s3:::${FRONTEND_BUCKET}/*\"}]}"

echo -n "$pool_id" > /provisioned/pool_id
echo "provisioned: pool=${pool_id} client=${client_id}"
