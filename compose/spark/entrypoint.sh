#!/bin/sh
# Renders spark-defaults.conf from env so secrets stay out of the repo.
# The only Polaris-specific value is the catalog URL; S3 settings are needed
# because credential vending is off (see docs/IMPLEMENTATION.md, phase 1).
set -eu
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
${C}.token-refresh-enabled      true
${C}.io-impl                    org.apache.iceberg.aws.s3.S3FileIO
${C}.s3.endpoint                ${S3_ENDPOINT}
${C}.s3.path-style-access       true
${C}.s3.access-key-id           ${S3_ACCESS_KEY}
${C}.s3.secret-access-key       ${S3_SECRET_KEY}
${C}.client.region              ${S3_REGION}
spark.driver.memory             2g
spark.ui.showConsoleProgress    false
EOF

exec "$@"
