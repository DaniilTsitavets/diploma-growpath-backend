#!/bin/bash
# Runs inside LocalStack once it is ready: Cognito, API Gateway (authorizer, routes, throttling), SNS/SQS/DLQ.
set -euo pipefail

POOL_NAME=growpath
# Fixed ids (LocalStack `_custom_id_`), so a client's .env.local and the URLs survive a LocalStack
# restart. On AWS the ids are assigned; these values are only for the local stack.
API_ID=growpath
POOL_ID=us-east-1_growpath
CLIENT_ID=growpathclient
CDN_ID=growpathspa  # lowercase: LocalStack looks the distribution up by the lowercase host
TEST_USER=check@growpath.test
TEST_PASSWORD='Passw0rd!Check'
EXPERT_USER=expert@growpath.test
EXPERT_PASSWORD='Passw0rd!Expert'
ADMIN_USER=admin@growpath.test
# Not stored in the repository: set ROOT_ADMIN_PASSWORD in .env. Empty means no admin user.
ADMIN_PASSWORD=${ROOT_ADMIN_PASSWORD:-}
# A user belongs to exactly one of these groups; the services read the group as the role.
USER_GROUP=users
EXPERT_GROUP=experts
ADMIN_GROUP=admins
STAGE=v1
COMMERCE=http://commerce:8000
ENTITLEMENT=http://entitlement:8000
PLANT_CARE=http://plant-care:8000
EXPERT_CONSULTATION=http://expert-consultation:8000
RATE_LIMIT=2
BURST_LIMIT=2
# Browser clients (Vite dev and preview servers). Keep in step with EXTRA_CORS_ALLOWED_ORIGINS in localstack-docker-compose.yaml.
CLIENT_ORIGINS='["http://127.0.0.1:5173","http://127.0.0.1:4173","http://localhost:5173","http://localhost:4173","http://*.cloudfront.localhost.localstack.cloud:4566"]'
FRONTEND_BUCKET=growpath-frontend

. /etc/growpath/provision/cognito.sh

api_id=$(awslocal apigateway create-rest-api --name growpath-gateway --tags "_custom_id_=${API_ID}" --query id --output text)
root_id=$(awslocal apigateway get-resources --rest-api-id "$api_id" --query 'items[0].id' --output text)
v1_id=$(awslocal apigateway create-resource --rest-api-id "$api_id" --parent-id "$root_id" --path-part v1 --query id --output text)
auth_id=$(awslocal apigateway create-authorizer --rest-api-id "$api_id" --name cognito --type COGNITO_USER_POOLS \
  --provider-arns "$pool_arn" --identity-source method.request.header.Authorization --query id --output text)

# Every route sets the identity headers from the verified JWT claims. A mapped header replaces the one
# the client sent, but only when the claim has a value: a token without `cognito:groups` would let a
# forged X-User-Groups through. That is why every user has one group (users, experts or admins);
# the admin API always assigns one.
IDENTITY_HEADERS="\"integration.request.header.X-Correlation-Id\":\"context.requestId\",\"integration.request.header.X-User-Id\":\"context.authorizer.claims.sub\",\"integration.request.header.X-User-Groups\":\"context.authorizer.claims['cognito:groups']\""

# Prints the id of /v1/<path>, creating the missing parts.
resource_for() {
  local parent=$v1_id part id
  for part in ${1//\// }; do
    id=$(awslocal apigateway get-resources --rest-api-id "$api_id" \
      --query "items[?parentId=='${parent}' && pathPart=='${part}'].id|[0]" --output text)
    if [ "$id" = None ]; then
      id=$(awslocal apigateway create-resource --rest-api-id "$api_id" --parent-id "$parent" \
        --path-part "$part" --query id --output text)
    fi
    parent=$id
  done
  echo "$parent"
}

# route <path under /v1> <http method> <upstream uri> [extra integration parameters] [method parameters]
route() {
  local resource_id method=$2 uri=$3 extra=${4:+$4,} declared=${5:-}
  resource_id=$(resource_for "$1")
  awslocal apigateway put-method --rest-api-id "$api_id" --resource-id "$resource_id" --http-method "$method" \
    --authorization-type COGNITO_USER_POOLS --authorizer-id "$auth_id" \
    ${declared:+--request-parameters "$declared"} >/dev/null
  awslocal apigateway put-integration --rest-api-id "$api_id" --resource-id "$resource_id" --http-method "$method" \
    --type HTTP_PROXY --integration-http-method "$method" --uri "$uri" \
    --request-parameters "{${extra}${IDENTITY_HEADERS}}" >/dev/null
}

# A prefix: the path itself and everything below it go to the same upstream path.
prefix_route() {
  route "$1" ANY "$2/v1/$1"
  route "$1/{proxy+}" ANY "$2/v1/$1/{proxy}" '"integration.request.path.proxy":"method.request.path.proxy"' \
    method.request.path.proxy=true
}

# The catalog and the plant profiles are readable without signing in. There is no authorizer, so the
# claims are empty and the identity headers are not mapped: a client-sent X-User-Id passes through, which
# is harmless because these routes do not read it. Never use this for a route that does.
# public_route <path under /v1> <http method> <upstream uri> [extra integration parameters] [method parameters]
public_route() {
  local resource_id method=$2 uri=$3 extra=${4:+$4,} declared=${5:-}
  resource_id=$(resource_for "$1")
  awslocal apigateway put-method --rest-api-id "$api_id" --resource-id "$resource_id" --http-method "$method" \
    --authorization-type NONE ${declared:+--request-parameters "$declared"} >/dev/null
  awslocal apigateway put-integration --rest-api-id "$api_id" --resource-id "$resource_id" --http-method "$method" \
    --type HTTP_PROXY --integration-http-method "$method" --uri "$uri" \
    --request-parameters "{${extra}\"integration.request.header.X-Correlation-Id\":\"context.requestId\"}" >/dev/null
}

public_route items GET "$COMMERCE/v1/items"
public_route 'items/{slug}' GET "$COMMERCE/v1/items/{slug}" '"integration.request.path.slug":"method.request.path.slug"' \
  method.request.path.slug=true
public_route 'plants/{slug}' GET "$PLANT_CARE/v1/plants/{slug}" '"integration.request.path.slug":"method.request.path.slug"' \
  method.request.path.slug=true
route orders POST "$COMMERCE/v1/orders"
prefix_route journals "$PLANT_CARE"
route 'updates/{proxy+}' ANY "$PLANT_CARE/v1/updates/{proxy}" '"integration.request.path.proxy":"method.request.path.proxy"' \
  method.request.path.proxy=true
prefix_route expert/tickets "$EXPERT_CONSULTATION"
# The user id comes from the token, never from the URL: entitlement serves any user id it is given.
route me GET "$EXPERT_CONSULTATION/v1/me"
route me/entitlement GET "$ENTITLEMENT/v1/me/entitlement"
prefix_route admin/users "$EXPERT_CONSULTATION"

awslocal apigateway create-deployment --rest-api-id "$api_id" --stage-name "$STAGE" >/dev/null
awslocal apigateway update-stage --rest-api-id "$api_id" --stage-name "$STAGE" --patch-operations \
  "op=replace,path=/*/*/throttling/rateLimit,value=${RATE_LIMIT}" \
  "op=replace,path=/*/*/throttling/burstLimit,value=${BURST_LIMIT}" >/dev/null

. /etc/growpath/provision/messaging-storage.sh

# The SPA build is uploaded to the frontend bucket. One CloudFront distribution serves both the SPA and
# the API, so the browser sees a single origin and the API needs no CORS: /v1/* goes to the gateway
# (the stage and path are in the origin path), everything else to the bucket. Unknown paths fall back
# to index.html for client-side routing. The gateway origin is `localhost.localstack.cloud`, which
# resolves to LocalStack itself; in AWS it is the execute-api domain with the stage as origin path.
awslocal s3api create-bucket --bucket "$FRONTEND_BUCKET" >/dev/null
distribution=none
if ! distribution=$(awslocal cloudfront create-distribution-with-tags --distribution-config-with-tags "{
 \"Tags\": {\"Items\": [{\"Key\": \"_custom_id_\", \"Value\": \"${CDN_ID}\"}]},
 \"DistributionConfig\": {
  \"CallerReference\": \"growpath-${api_id}\",
  \"Comment\": \"growpath spa and api\",
  \"Enabled\": true,
  \"DefaultRootObject\": \"index.html\",
  \"Origins\": {\"Quantity\": 2, \"Items\": [
    {\"Id\": \"frontend\", \"DomainName\": \"${FRONTEND_BUCKET}.s3.localhost.localstack.cloud\",
     \"S3OriginConfig\": {\"OriginAccessIdentity\": \"\"}},
    {\"Id\": \"gateway\", \"DomainName\": \"localhost.localstack.cloud\",
     \"OriginPath\": \"/restapis/${api_id}/${STAGE}/_user_request_\",
     \"CustomOriginConfig\": {\"HTTPPort\": 4566, \"HTTPSPort\": 4566, \"OriginProtocolPolicy\": \"http-only\"}}]},
  \"DefaultCacheBehavior\": {\"TargetOriginId\": \"frontend\", \"ViewerProtocolPolicy\": \"allow-all\",
    \"MinTTL\": 0, \"ForwardedValues\": {\"QueryString\": false, \"Cookies\": {\"Forward\": \"none\"}}},
  \"CacheBehaviors\": {\"Quantity\": 1, \"Items\": [
    {\"PathPattern\": \"/v1/*\", \"TargetOriginId\": \"gateway\", \"ViewerProtocolPolicy\": \"allow-all\",
     \"AllowedMethods\": {\"Quantity\": 7, \"Items\": [\"GET\",\"HEAD\",\"OPTIONS\",\"PUT\",\"POST\",\"PATCH\",\"DELETE\"]},
     \"MinTTL\": 0, \"DefaultTTL\": 0, \"MaxTTL\": 0,
     \"ForwardedValues\": {\"QueryString\": true, \"Cookies\": {\"Forward\": \"none\"},
       \"Headers\": {\"Quantity\": 3, \"Items\": [\"Authorization\", \"Content-Type\", \"Idempotency-Key\"]}}}]},
  \"CustomErrorResponses\": {\"Quantity\": 2, \"Items\": [
    {\"ErrorCode\": 403, \"ResponsePagePath\": \"/index.html\", \"ResponseCode\": \"200\", \"ErrorCachingMinTTL\": 0},
    {\"ErrorCode\": 404, \"ResponsePagePath\": \"/index.html\", \"ResponseCode\": \"200\", \"ErrorCachingMinTTL\": 0}]}
 }
}" --query 'Distribution.[Id,DomainName]' --output text); then
  echo "warning: CloudFront distribution not created; the API and the other services are unaffected" >&2
  distribution=none
fi

echo "provisioned: api=${api_id} stage=${STAGE} pool=${pool_id} client=${client_id} cdn=${distribution}"
