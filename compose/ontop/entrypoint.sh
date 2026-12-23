#!/bin/sh
# Adds the Trino password from the environment to Ontop's connection settings
# (/tmp/trino.properties), then runs Ontop.
#   no arguments          the SPARQL endpoint, with the lab's ontology, mapping, lenses and facts
#   ontop materialize ... the same files, for a one-off materialisation
#   ontop <other> ...     any other Ontop command, as given (pass -p /tmp/trino.properties)
set -eu
umask 077
{ cat /ontology/ontop/trino.properties; printf '\njdbc.password=%s\n' "$TRINO_ONTOP_PASSWORD"; } > /tmp/trino.properties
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
  --properties /tmp/trino.properties \
  "$@"
