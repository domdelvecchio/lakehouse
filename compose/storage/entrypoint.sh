#!/bin/sh
# Writes the SeaweedFS S3 identity and IAM/STS files from env, then starts a single-node server.
#
# s3.json   static identities (access keys). lab-admin is used by Polaris to write
#           table metadata and to call STS.
# iam.json  STS settings and the LakeData role. Polaris calls AssumeRole on it and hands
#           the short-lived, table-scoped credentials to Spark, Trino and DuckDB.
set -eu

ACCOUNT=000000000000
# Stable signing key for STS session tokens, derived from the S3 secret (no extra secret to manage).
SIGNING_KEY=$(printf '%s' "sts:${S3_SECRET_KEY}" | sha256sum | cut -d' ' -f1 | base64 | tr -d '\n')

cat > /tmp/s3.json <<EOF
{
  "identities": [
    {
      "name": "lab-admin",
      "credentials": [{ "accessKey": "${S3_ACCESS_KEY}", "secretKey": "${S3_SECRET_KEY}" }],
      "actions": ["Admin", "Read", "Write", "List", "Tagging"]
    }
  ]
}
EOF

cat > /tmp/iam.json <<EOF
{
  "sts": {
    "tokenDuration": "1h",
    "maxSessionLength": "12h",
    "issuer": "seaweedfs-sts",
    "signingKey": "${SIGNING_KEY}",
    "accountId": "${ACCOUNT}"
  },
  "policies": [
    {
      "name": "LakeDataPolicy",
      "document": {
        "Version": "2012-10-17",
        "Statement": [
          {
            "Effect": "Allow",
            "Action": ["s3:*"],
            "Resource": ["arn:aws:s3:::${LAKE_BUCKET}", "arn:aws:s3:::${LAKE_BUCKET}/*"]
          }
        ]
      }
    }
  ],
  "roles": [
    {
      "roleName": "LakeData",
      "roleArn": "arn:aws:iam::${ACCOUNT}:role/LakeData",
      "attachedPolicies": ["LakeDataPolicy"],
      "maxSessionDuration": 43200,
      "trustPolicy": {
        "Version": "2012-10-17",
        "Statement": [
          {
            "Effect": "Allow",
            "Principal": { "AWS": "arn:aws:iam::${ACCOUNT}:user/lab-admin" },
            "Action": "sts:AssumeRole"
          }
        ]
      }
    }
  ]
}
EOF

exec weed server \
  -dir=/data \
  -ip.bind=0.0.0.0 \
  -master.volumeSizeLimitMB=1024 \
  -volume.max=0 \
  -s3 -s3.port=8333 -s3.config=/tmp/s3.json -s3.iam.config=/tmp/iam.json
