# Shared by the LocalStack init script and the moto provisioner; `awslocal` is defined by the caller.
# Sign-up is closed: only an admin creates users. Real Cognito enforces this; LocalStack does not (a
# self-signed-up user stays UNCONFIRMED, cannot sign in, and has no group, so no service lets it in).
pool_id=$(awslocal cognito-idp create-user-pool --pool-name "$POOL_NAME" --user-pool-tags "_custom_id_=${POOL_ID}" \
  --admin-create-user-config AllowAdminCreateUserOnly=true --query UserPool.Id --output text)
pool_arn="arn:aws:cognito-idp:${AWS_DEFAULT_REGION:-us-east-1}:000000000000:userpool/${pool_id}"
client_id=$(awslocal cognito-idp create-user-pool-client --user-pool-id "$pool_id" --client-name "_custom_id_:${CLIENT_ID}" \
  --explicit-auth-flows ALLOW_USER_PASSWORD_AUTH ALLOW_REFRESH_TOKEN_AUTH --query UserPoolClient.ClientId --output text)
awslocal cognito-idp admin-create-user --user-pool-id "$pool_id" --username "$TEST_USER" \
  --message-action SUPPRESS >/dev/null
awslocal cognito-idp admin-set-user-password --user-pool-id "$pool_id" --username "$TEST_USER" \
  --password "$TEST_PASSWORD" --permanent
awslocal cognito-idp create-group --user-pool-id "$pool_id" --group-name "$USER_GROUP" >/dev/null
awslocal cognito-idp create-group --user-pool-id "$pool_id" --group-name "$EXPERT_GROUP" >/dev/null
awslocal cognito-idp create-group --user-pool-id "$pool_id" --group-name "$ADMIN_GROUP" >/dev/null
awslocal cognito-idp admin-create-user --user-pool-id "$pool_id" --username "$EXPERT_USER" \
  --message-action SUPPRESS >/dev/null
awslocal cognito-idp admin-set-user-password --user-pool-id "$pool_id" --username "$EXPERT_USER" \
  --password "$EXPERT_PASSWORD" --permanent
awslocal cognito-idp admin-add-user-to-group --user-pool-id "$pool_id" --username "$TEST_USER" \
  --group-name "$USER_GROUP"
awslocal cognito-idp admin-add-user-to-group --user-pool-id "$pool_id" --username "$EXPERT_USER" \
  --group-name "$EXPERT_GROUP"
create_admin() {
  awslocal cognito-idp admin-create-user --user-pool-id "$pool_id" --username "$ADMIN_USER" \
    --message-action SUPPRESS >/dev/null
  awslocal cognito-idp admin-set-user-password --user-pool-id "$pool_id" --username "$ADMIN_USER" \
    --password "$ADMIN_PASSWORD" --permanent
  awslocal cognito-idp admin-add-user-to-group --user-pool-id "$pool_id" --username "$ADMIN_USER" \
    --group-name "$ADMIN_GROUP"
}
# A bad password must not stop the rest of the stack from being provisioned.
if [ -z "$ADMIN_PASSWORD" ]; then
  echo "ROOT_ADMIN_PASSWORD is empty: the admin user ${ADMIN_USER} is not created"
elif ! create_admin; then
  echo "WARNING: the admin user ${ADMIN_USER} was not created; ROOT_ADMIN_PASSWORD must satisfy the pool" \
    "password policy (8+ characters with upper and lower case letters, a digit and a symbol)"
  awslocal cognito-idp admin-delete-user --user-pool-id "$pool_id" --username "$ADMIN_USER" 2>/dev/null || true
fi
