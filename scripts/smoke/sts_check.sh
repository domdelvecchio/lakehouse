#!/bin/sh
# Checks SeaweedFS STS end to end: AssumeRole with static keys, then use the temporary
# credentials (with session token) to write, read and delete an object, and confirm that
# a session policy scoped to one prefix blocks writes elsewhere.
# Runs in the amazon/aws-cli image on the lakehouse network.
set -eu
EP=http://storage:8333
ROLE=arn:aws:iam::000000000000:role/LakeData
B=${LAKE_BUCKET}

assume() { # assume [session-policy-json]
  if [ $# -ge 1 ]; then
    aws sts assume-role --endpoint-url $EP --role-arn $ROLE --role-session-name sts-check \
      --duration-seconds 900 --policy "$1" --output text \
      --query 'Credentials.[AccessKeyId,SecretAccessKey,SessionToken]'
  else
    aws sts assume-role --endpoint-url $EP --role-arn $ROLE --role-session-name sts-check \
      --duration-seconds 900 --output text \
      --query 'Credentials.[AccessKeyId,SecretAccessKey,SessionToken]'
  fi
}

as_session() { # as_session "<id> <secret> <token>" aws-args...
  set -- $1 "$@"; id=$1 secret=$2 token=$3; shift 4
  AWS_ACCESS_KEY_ID=$id AWS_SECRET_ACCESS_KEY=$secret AWS_SESSION_TOKEN=$token aws --endpoint-url $EP "$@"
}

echo "1. AssumeRole with static keys"
CREDS=$(assume)
echo "   ok: got temporary credentials"

echo "2. Write, read, delete with temporary credentials"
echo hello > /tmp/obj
as_session "$CREDS" s3 cp /tmp/obj s3://$B/sts-check/a.txt --quiet
as_session "$CREDS" s3 cp s3://$B/sts-check/a.txt - | grep -q hello
as_session "$CREDS" s3 rm s3://$B/sts-check/a.txt --quiet
echo "   ok"

echo "3. Session policy scoped to sts-check/allowed/ blocks other prefixes"
POLICY='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":["s3:*"],"Resource":["arn:aws:s3:::'$B'/sts-check/allowed/*"]}]}'
SCOPED=$(assume "$POLICY")
as_session "$SCOPED" s3 cp /tmp/obj s3://$B/sts-check/allowed/b.txt --quiet
echo "   ok: write inside scope allowed"
if as_session "$SCOPED" s3 cp /tmp/obj s3://$B/sts-check/denied/c.txt --quiet 2>/dev/null; then
  echo "   FAIL: write outside scope was allowed (session policy not enforced)"
  as_session "$CREDS" s3 rm s3://$B/sts-check/denied/c.txt --quiet || true
  SCOPE_OK=no
else
  echo "   ok: write outside scope denied"
  SCOPE_OK=yes
fi
as_session "$CREDS" s3 rm s3://$B/sts-check/allowed/b.txt --quiet || true

[ "$SCOPE_OK" = yes ] && echo "STS check passed." || { echo "STS check: vending works, scoping NOT enforced."; exit 2; }
