#!/bin/sh
# Creates the lake catalog, the medallion namespaces, roles and the engineer and
# analyst principals in Polaris.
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

grant() { # grant CATALOG_ROLE GRANT_JSON what
  code=$(api PUT "/api/management/v1/catalogs/$CATALOG/catalog-roles/$1/grants" "{\"grant\": $2}")
  expect "200 201" "$code" "$3"
}

# 2. Let the catalog_admin role (held by root's service_admin role) manage tables.
grant catalog_admin '{"type": "catalog", "privilege": "CATALOG_MANAGE_CONTENT"}' "catalog_admin: manage content"

# 3. Namespaces
for ns in bronze silver gold; do
  code=$(api POST "/api/catalog/v1/$CATALOG/namespaces" "{\"namespace\": [\"$ns\"]}")
  expect "200 409" "$code" "namespace $ns"
done

# 4. Roles. Access to data is decided here, for every engine:
#      engineer -> engineer_role -> lake_engineer: manage everything in the catalog
#      analyst  -> analyst_role  -> lake_analyst:  read silver and gold; bronze is not granted
#    Polaris vends storage credentials only for tables a principal may read, so an engine
#    acting for the analyst cannot reach bronze files either.
for r in engineer_role analyst_role; do
  code=$(api POST /api/management/v1/principal-roles "{\"principalRole\": {\"name\": \"$r\"}}")
  expect "201 409" "$code" "principal role $r"
done
for r in lake_engineer lake_analyst; do
  code=$(api POST "/api/management/v1/catalogs/$CATALOG/catalog-roles" "{\"catalogRole\": {\"name\": \"$r\"}}")
  expect "201 409" "$code" "catalog role $r"
done

grant lake_engineer '{"type": "catalog", "privilege": "CATALOG_MANAGE_CONTENT"}' "lake_engineer: manage content"

# The analyst may list namespaces (so SHOW SCHEMAS works; bronze's name is visible, its tables are not).
grant lake_analyst '{"type": "catalog", "privilege": "NAMESPACE_LIST"}' "lake_analyst: list namespaces"
for ns in silver gold; do
  for p in NAMESPACE_READ_PROPERTIES TABLE_LIST TABLE_READ_PROPERTIES TABLE_READ_DATA; do
    grant lake_analyst "{\"type\": \"namespace\", \"namespace\": [\"$ns\"], \"privilege\": \"$p\"}" \
      "lake_analyst: $p on $ns"
  done
done

for pair in engineer_role:lake_engineer analyst_role:lake_analyst; do
  pr=${pair%%:*} cr=${pair##*:}
  code=$(api PUT "/api/management/v1/principal-roles/$pr/catalog-roles/$CATALOG" "{\"catalogRole\": {\"name\": \"$cr\"}}")
  expect "200 201" "$code" "$pr holds $cr"
done

# 5. Principals. Polaris generates each principal's client id and secret; they are saved
#    to the polaris-creds volume (readable only by the lab's containers) as <name>.env.
#    A principal is created once; its credentials are reset only if the saved file is lost.
save_creds() { # save_creds NAME (from /tmp/resp)
  id=$(sed -n 's/.*"clientId" *: *"\([^"]*\)".*/\1/p' /tmp/resp)
  secret=$(sed -n 's/.*"clientSecret" *: *"\([^"]*\)".*/\1/p' /tmp/resp)
  [ -n "$id" ] && [ -n "$secret" ] || { echo "FAIL no credentials in response for $1"; exit 1; }
  umask 022   # engines run as non-root users; the volume itself is the boundary
  printf 'POLARIS_CLIENT_ID=%s\nPOLARIS_CLIENT_SECRET=%s\n' "$id" "$secret" > "/creds/$1.env"
}

for pair in engineer:engineer_role analyst:analyst_role; do
  p=${pair%%:*} pr=${pair##*:}
  code=$(api GET "/api/management/v1/principals/$p")
  if [ "$code" = 404 ]; then
    code=$(api POST /api/management/v1/principals \
      "{\"principal\": {\"name\": \"$p\"}, \"credentialRotationRequired\": false}")
    expect "201" "$code" "principal $p created"
    save_creds "$p"
  elif [ ! -s "/creds/$p.env" ]; then
    code=$(api POST "/api/management/v1/principals/$p/reset" '{}')
    expect "200" "$code" "principal $p: credentials lost, reset"
    save_creds "$p"
  else
    expect "200" "$code" "principal $p exists, credentials kept"
  fi
  code=$(api PUT "/api/management/v1/principals/$p/principal-roles" "{\"principalRole\": {\"name\": \"$pr\"}}")
  expect "200 201" "$code" "$p holds $pr"
done

echo "Polaris setup complete."
