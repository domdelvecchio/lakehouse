#!/bin/sh
# Writes Ontop's connection settings (/tmp/db.properties) with the secret from the environment,
# then runs Ontop. ONTOP_DB chooses the database:
#   trino (default)  Trino as the read-only user `ontop` (ontology/ontop/trino.properties + password)
#   databricks       the Databricks SQL warehouse (phase 7): DATABRICKS_HOST, DATABRICKS_HTTP_PATH,
#                    DATABRICKS_TOKEN, catalog DATABRICKS_CATALOG (default lakehouse)
# Arguments:
#   no arguments          the SPARQL endpoint, with the lab's ontology, mapping, lenses and facts
#   ontop materialize ... the same files, for a one-off materialisation
#   ontop <other> ...     any other Ontop command, as given (pass -p /tmp/db.properties)
set -eu
umask 077
case "${ONTOP_DB:-trino}" in
  trino)
    { cat /ontology/ontop/trino.properties; printf '\njdbc.password=%s\n' "$TRINO_ONTOP_PASSWORD"; } > /tmp/db.properties ;;
  databricks)
    : "${DATABRICKS_HOST:?}" "${DATABRICKS_HTTP_PATH:?}" "${DATABRICKS_TOKEN:?}"
    host=$(printf '%s' "$DATABRICKS_HOST" | sed -e 's#^https://##' -e 's#/*$##')
    { cat /ontology/ontop/databricks.properties
      printf '\njdbc.url=jdbc:databricks://%s:443/default;transportMode=http;ssl=1;AuthMech=3;httpPath=%s;ConnCatalog=%s;ConnSchema=gold\n' \
        "$host" "$DATABRICKS_HTTP_PATH" "${DATABRICKS_CATALOG:-lakehouse}"
      printf 'jdbc.password=%s\n' "$DATABRICKS_TOKEN"; } > /tmp/db.properties ;;
  *) echo "Unknown ONTOP_DB=$ONTOP_DB (trino or databricks)" >&2; exit 1 ;;
esac
# Kept for the recipes that pass -p /tmp/trino.properties.
[ "${ONTOP_DB:-trino}" = trino ] && cp /tmp/db.properties /tmp/trino.properties
[ $# -gt 0 ] || set -- ontop endpoint
cmd=$2; shift 2
case "$cmd" in
  endpoint|materialize) ;;
  *) exec /opt/ontop/entrypoint.sh ontop "$cmd" "$@" ;;
esac
# Fixed facts: the SKOS vocabularies and the metric descriptions (written by `just ontology`).
FACTS=/ontology/build/facts.ttl
[ -s "$FACTS" ] || { echo "Missing $FACTS: run \`just ontology\` first" >&2; exit 1; }
exec /opt/ontop/entrypoint.sh ontop "$cmd" \
  --ontology /ontology/olist.ttl \
  --mapping /ontology/mappings/olist.obda \
  --lenses /ontology/mappings/lenses.json \
  --facts "$FACTS" --facts-format turtle \
  --enable-annotations \
  --properties /tmp/db.properties \
  "$@"
