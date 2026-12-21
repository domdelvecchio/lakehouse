#!/bin/sh
# Renders spark-defaults.conf from env so secrets stay out of the repo.
# Spark knows only the catalog URL and its catalog login. Polaris vends the storage
# endpoint and short-lived, table-scoped S3 credentials with each table it loads.
set -eu
# Spark writes bronze, so it acts as the Polaris engineer principal (saved by polaris-setup).
. /run/polaris-creds/engineer.env
mkdir -p "$SPARK_CONF_DIR"
C=spark.sql.catalog.${LAKE_CATALOG}

cat > "$SPARK_CONF_DIR/spark-defaults.conf" <<EOF
spark.sql.extensions            org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions
spark.sql.defaultCatalog        ${LAKE_CATALOG}
${C}                            org.apache.iceberg.spark.SparkCatalog
${C}.type                       rest
${C}.uri                        ${POLARIS_URI}
${C}.warehouse                  ${LAKE_CATALOG}
${C}.credential                 ${POLARIS_CLIENT_ID}:${POLARIS_CLIENT_SECRET}
${C}.scope                      PRINCIPAL_ROLE:ALL
${C}.oauth2-server-uri          ${POLARIS_URI}/v1/oauth/tokens
${C}.token-refresh-enabled      true
${C}.header.X-Iceberg-Access-Delegation  vended-credentials
${C}.io-impl                    org.apache.iceberg.aws.s3.S3FileIO
spark.driver.memory             2g
spark.ui.showConsoleProgress    false
EOF

exec "$@"
