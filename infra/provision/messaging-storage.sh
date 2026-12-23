# Shared by the LocalStack init script and the moto provisioner; `awslocal` is defined by the caller.
# A subscriber queue with its dead-letter queue; prints the queue ARN. Short visibility timeout and
# two receives keep the DLQ demo quick.
create_queue_with_dlq() {
  local queue_name=$1 dlq_name=$2 dlq_url dlq_arn queue_url
  dlq_url=$(awslocal sqs create-queue --queue-name "$dlq_name" --query QueueUrl --output text)
  dlq_arn=$(awslocal sqs get-queue-attributes --queue-url "$dlq_url" --attribute-names QueueArn --query Attributes.QueueArn --output text)
  queue_url=$(awslocal sqs create-queue --queue-name "$queue_name" --attributes \
    "{\"VisibilityTimeout\":\"1\",\"RedrivePolicy\":\"{\\\"deadLetterTargetArn\\\":\\\"${dlq_arn}\\\",\\\"maxReceiveCount\\\":\\\"2\\\"}\"}" \
    --query QueueUrl --output text)
  awslocal sqs get-queue-attributes --queue-url "$queue_url" --attribute-names QueueArn --query Attributes.QueueArn --output text
}

# Subscribe a queue to a topic with raw delivery; the optional third argument is a filter policy
# on the event_type message attribute.
subscribe_queue() {
  local topic_arn=$1 queue_arn=$2 filter_policy=${3:-} subscription_arn
  subscription_arn=$(awslocal sns subscribe --topic-arn "$topic_arn" --protocol sqs \
    --notification-endpoint "$queue_arn" --attributes RawMessageDelivery=true \
    --query SubscriptionArn --output text)
  if [ -n "$filter_policy" ]; then
    awslocal sns set-subscription-attributes --subscription-arn "$subscription_arn" \
      --attribute-name FilterPolicy --attribute-value "$filter_policy"
  fi
}

# commerce publishes order.placed; entitlement and plant-care consume it.
order_topic_arn=$(awslocal sns create-topic --name order-placed --query TopicArn --output text)
subscribe_queue "$order_topic_arn" "$(create_queue_with_dlq entitlement-order-placed order-placed-dlq)"
subscribe_queue "$order_topic_arn" \
  "$(create_queue_with_dlq plant-care-order-placed plant-care-order-placed-dlq)"

# expert-consultation publishes ticket.created|answered|cancelled; entitlement needs only the
# two that change its quota.
ticket_topic_arn=$(awslocal sns create-topic --name ticket-events --query TopicArn --output text)
subscribe_queue "$ticket_topic_arn" \
  "$(create_queue_with_dlq entitlement-ticket-events entitlement-ticket-events-dlq)" \
  '{"event_type":["ticket.created","ticket.cancelled"]}'
# plant-care shows the whole ticket lifecycle, so its subscription has no filter.
subscribe_queue "$ticket_topic_arn" \
  "$(create_queue_with_dlq plant-care-ticket-events plant-care-ticket-events-dlq)"

# plant-care publishes escalation.requested; expert-consultation subscribes with its own queue.
escalation_topic_arn=$(awslocal sns create-topic --name escalation-requested --query TopicArn --output text)
subscribe_queue "$escalation_topic_arn" \
  "$(create_queue_with_dlq expert-escalation-requested expert-escalation-requested-dlq)"

# plant-care issues presigned URLs for update photos; only object keys are stored in its database.
awslocal s3api create-bucket --bucket growpath-photos >/dev/null
awslocal s3api put-bucket-cors --bucket growpath-photos --cors-configuration "{\"CORSRules\":[{\"AllowedOrigins\":${CLIENT_ORIGINS},\"AllowedMethods\":[\"PUT\",\"GET\"],\"AllowedHeaders\":[\"Content-Type\",\"*\"],\"ExposeHeaders\":[\"ETag\"]}]}"

# Catalog images are public. The policy allows reading objects only, never listing the bucket, so a guest
# can open <base>/<slug>.webp but cannot enumerate it. scripts/upload-catalog-images.py fills it.
awslocal s3api create-bucket --bucket growpath-media >/dev/null
awslocal s3api put-bucket-policy --bucket growpath-media --policy '{"Version":"2012-10-17","Statement":[{"Sid":"PublicReadObjects","Effect":"Allow","Principal":"*","Action":"s3:GetObject","Resource":"arn:aws:s3:::growpath-media/*"}]}'
