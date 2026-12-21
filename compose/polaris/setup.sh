#!/bin/sh
# Creates the lake catalog and the medallion namespaces in Polaris.
# Safe to run again: existing objects are kept; catalog properties are re-applied.
set -eu

POLARIS=http://polaris:8181
CATALOG=${LAKE_CATALOG}
BASE="s3://${LAKE_BUCKET}/${CATALOG}"

TOKEN=$(curl -sf -X POST "$POLARIS/api/catalog/v1/oauth/tokens" \
  -d grant_type=client_credentials \
  -d client_id="$POLARIS_ROOT_CLIENT_ID" \
  -d client_secret="$POLARIS_ROOT_CLIENT_SECRET" \
  -d scope=PRINCIPAL_ROLE:ALL |
  sed -n 's/.*"access_token" *: *"\([^"]*\)".*/\1/p')
[ -n "$TOKEN" ] || { echo "Could not get a Polaris token"; exit 1; }

# api METHOD PATH [BODY] -> prints HTTP status, body in /tmp/resp
api() {
  if [ $# -ge 3 ]; then
    curl -s -o /tmp/resp -w '%{http_code}' -X "$1" "$POLARIS$2" \
      -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d "$3"
  else
    curl -s -o /tmp/resp -w '%{http_code}' -X "$1" "$POLARIS$2" \
      -H "Authorization: Bearer $TOKEN"
  fi
}

expect() { # expect "allowed codes" actual what
  case " $1 " in *" $2 "*) echo "ok   $3 ($2)";; *) echo "FAIL $3 ($2)"; cat /tmp/resp; echo; exit 1;; esac
}

# 1. Catalog with credential vending: Polaris calls AssumeRole on SeaweedFS's STS for
#    the LakeData role, scoped to each table's location, and hands the temporary
#    credentials and the storage endpoint to engines. Engines need no S3 config.
#    Catalog properties are re-applied to an existing catalog; storage settings are
#    not (`just nuke` to recreate the catalog after changing them).
#
#    drop-with-purge: DROP TABLE from Trino (and dbt seeds) also deletes the table's
#    files. Polaris refuses such drops unless the catalog allows them.
PROPS="{ \"default-base-location\": \"$BASE\", \"polaris.config.drop-with-purge.enabled\": \"true\" }"
code=$(api GET "/api/management/v1/catalogs/$CATALOG")
if [ "$code" = 404 ]; then
  code=$(api POST /api/management/v1/catalogs "{
    \"catalog\": {
      \"name\": \"$CATALOG\",
      \"type\": \"INTERNAL\",
      \"readOnly\": false,
      \"properties\": $PROPS,
      \"storageConfigInfo\": {
        \"storageType\": \"S3\",
        \"allowedLocations\": [\"$BASE\"],
        \"endpoint\": \"http://storage:8333\",
        \"endpointInternal\": \"http://storage:8333\",
        \"pathStyleAccess\": true,
        \"roleArn\": \"arn:aws:iam::000000000000:role/LakeData\",
        \"stsEndpoint\": \"http://storage:8333\",
        \"region\": \"$S3_REGION\"
      }
    }
  }")
  expect "200 201" "$code" "create catalog $CATALOG"
else
  expect "200" "$code" "catalog $CATALOG exists"
  version=$(sed -n 's/.*"entityVersion" *: *\([0-9]*\).*/\1/p' /tmp/resp)
  code=$(api PUT "/api/management/v1/catalogs/$CATALOG" \
    "{ \"currentEntityVersion\": $version, \"properties\": $PROPS }")
  expect "200" "$code" "update catalog properties"
fi

# 2. Let the catalog_admin role (held by root's service_admin role) manage tables.
code=$(api PUT "/api/management/v1/catalogs/$CATALOG/catalog-roles/catalog_admin/grants" \
  '{"type": "catalog", "privilege": "CATALOG_MANAGE_CONTENT"}')
expect "200 201" "$code" "grant CATALOG_MANAGE_CONTENT"

# 3. Namespaces
for ns in bronze silver gold; do
  code=$(api POST "/api/catalog/v1/$CATALOG/namespaces" "{\"namespace\": [\"$ns\"]}")
  expect "200 409" "$code" "namespace $ns"
done

echo "Polaris setup complete."
