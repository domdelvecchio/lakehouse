#!/bin/sh
# Creates the lake catalog, its namespaces, roles and the engineer, analyst, bi and ai
# principals in Polaris.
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

# 3. Namespaces: the medallion layers, plus semantic (helper models for the metrics
#    layer), metrics (tables generated from MetricFlow for BI tools) and experiment (AI
#    experiment results, phase 6).
for ns in bronze silver gold semantic metrics experiment; do
  code=$(api POST "/api/catalog/v1/$CATALOG/namespaces" "{\"namespace\": [\"$ns\"]}")
  expect "200 409" "$code" "namespace $ns"
done

# 4. Roles. Access to data is decided here, for every engine:
#      engineer -> engineer_role -> lake_engineer: manage everything in the catalog
#      analyst  -> analyst_role  -> lake_analyst:  read silver, gold, semantic, metrics; not bronze
#      bi       -> bi_role       -> lake_bi:       read metrics only (Superset)
#      ai       -> ai_role       -> lake_ai:       read gold only (the AI experiment's run_sql)
#    Polaris vends storage credentials only for tables a principal may read, so an engine
#    acting for the analyst cannot reach bronze files either.
for r in engineer_role analyst_role bi_role ai_role; do
  code=$(api POST /api/management/v1/principal-roles "{\"principalRole\": {\"name\": \"$r\"}}")
  expect "201 409" "$code" "principal role $r"
done
for r in lake_engineer lake_analyst lake_bi lake_ai; do
  code=$(api POST "/api/management/v1/catalogs/$CATALOG/catalog-roles" "{\"catalogRole\": {\"name\": \"$r\"}}")
  expect "201 409" "$code" "catalog role $r"
done

grant lake_engineer '{"type": "catalog", "privilege": "CATALOG_MANAGE_CONTENT"}' "lake_engineer: manage content"

read_ns() { # read_ns CATALOG_ROLE NAMESPACE...: read-only access to the tables and views of each namespace
  # VIEW_LIST matters even without views: Trino lists views along with tables
  # (information_schema.tables, which BI tools use), and fails if it may not.
  r=$1; shift
  for ns in "$@"; do
    for p in NAMESPACE_READ_PROPERTIES TABLE_LIST TABLE_READ_PROPERTIES TABLE_READ_DATA VIEW_LIST VIEW_READ_PROPERTIES; do
      grant "$r" "{\"type\": \"namespace\", \"namespace\": [\"$ns\"], \"privilege\": \"$p\"}" "$r: $p on $ns"
    done
  done
}

# Readers may list namespaces (so SHOW SCHEMAS works; names are visible, ungranted tables are not).
for r in lake_analyst lake_bi lake_ai; do
  grant "$r" '{"type": "catalog", "privilege": "NAMESPACE_LIST"}' "$r: list namespaces"
done
read_ns lake_analyst silver gold semantic metrics
read_ns lake_bi metrics
read_ns lake_ai gold

for pair in engineer_role:lake_engineer analyst_role:lake_analyst bi_role:lake_bi ai_role:lake_ai; do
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

for pair in engineer:engineer_role analyst:analyst_role bi:bi_role ai:ai_role; do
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
