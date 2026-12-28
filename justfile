# Local lakehouse lab. Run `just` to list recipes.
set windows-shell := ["powershell.exe", "-NoLogo", "-NoProfile", "-Command"]

dc := "docker compose --env-file compose/versions.env --env-file .env -f compose/docker-compose.yml"
core := dc + " --profile core"
gov := dc + " --profile core --profile governance"
sem := dc + " --profile core --profile semantic"
ont := dc + " --profile core --profile ontology"
all := dc + " --profile core --profile governance --profile semantic --profile ontology --profile ingest --profile databricks"

default:
    @just --list

# Create .env, or add new keys from .env.example (random secrets; existing values kept)
init:
    @powershell -NoProfile -ExecutionPolicy Bypass -File scripts/init-env.ps1

# Start the core stack and wait until it is healthy
up: init
    {{core}} up -d --build --wait

# Start the core stack plus OpenMetadata (http://localhost:8585)
up-gov: init
    {{gov}} up -d --build --wait

# Start the core stack plus Superset (http://localhost:8088)
up-semantic: init
    {{sem}} up -d --build --wait

# Start the core stack plus Ontop (SPARQL at http://localhost:8081/sparql), through `just ontology`
up-ontology: init
    {{core}} up -d --build --wait
    just ontology

# Stop the stack (all profiles), keep data
down:
    {{all}} down

# Stop the stack (all profiles) and delete all data volumes
nuke:
    {{all}} down -v

# Show service status
ps:
    {{core}} ps -a

# Follow logs of one service
logs service:
    {{core}} logs -f {{service}}

# Phase 1 exit check: Spark writes, Trino and DuckDB read, through Polaris
smoke:
    $id = [guid]::NewGuid().ToString(); {{core}} exec -T spark /opt/spark/bin/spark-submit --master 'local[*]' scripts/smoke/spark_write.py $id; if ($LASTEXITCODE -ne 0) { exit 1 }; {{core}} exec -T tools python scripts/smoke/read_check.py $id; exit $LASTEXITCODE

# Phase 2: download Olist from Kaggle (needs KAGGLE_API_TOKEN in .env), verify checksums
download:
    {{core}} exec -T tools python ingest/download.py

# Phase 2: load the CSVs into bronze Iceberg tables with Spark
load:
    {{core}} exec -T spark /opt/spark/bin/spark-submit --master 'local[*]' --conf spark.log.level=WARN ingest/load_bronze.py

# Run dbt in the tools container, e.g. `just dbt build` or `just dbt test -s gold`
dbt *args:
    {{core}} exec -T -w /work/dbt tools dbt {{args}}

# Phase 2 check: gold totals (DuckDB) equal bronze totals (Trino)
reconcile:
    {{core}} exec -T tools python scripts/checks/gold_reconcile.py

# Phase 2 end to end: download, load bronze, dbt build, reconcile
pipeline: download load (dbt "build") reconcile

# SeaweedFS STS round trip: AssumeRole, use temporary keys, session policy enforced
sts-check:
    @$e = Get-Content .env | ConvertFrom-StringData; docker run --rm --network lakehouse_default -v "${PWD}/scripts/smoke:/s:ro" -e LAKE_BUCKET=lakehouse -e AWS_ACCESS_KEY_ID=$($e.S3_ACCESS_KEY) -e AWS_SECRET_ACCESS_KEY=$($e.S3_SECRET_KEY) -e AWS_REGION=us-east-1 --entrypoint /bin/sh amazon/aws-cli:2.44.5 /s/sts_check.sh; exit $LASTEXITCODE

# Credentials Polaris vends for bronze.smoke reach that table only (run after smoke)
scope-check:
    @$f = New-TemporaryFile; try { {{core}} exec -T tools python scripts/smoke/vend.py bronze smoke | Set-Content -Encoding ascii $f; docker run --rm --network lakehouse_default --env-file $f -v "${PWD}/scripts/smoke:/s:ro" --entrypoint /bin/sh amazon/aws-cli:2.44.5 /s/vended_scope_check.sh; $code = $LASTEXITCODE } finally { Remove-Item $f }; exit $code

# Phase 3 exit check: analyst is refused on bronze from Trino and DuckDB, reads gold, cannot write
access-check:
    {{core}} exec -T tools python scripts/checks/access_check.py
    @$f = New-TemporaryFile; try { {{core}} exec -T tools python scripts/smoke/vend.py gold fct_orders analyst | Set-Content -Encoding ascii $f; 'Storage credentials vended to the analyst for gold.fct_orders:'; docker run --rm --network lakehouse_default --env-file $f -v "${PWD}/scripts/smoke:/s:ro" --entrypoint /bin/sh amazon/aws-cli:2.44.5 /s/vended_scope_check.sh read-only; $code = $LASTEXITCODE } finally { Remove-Item $f }; exit $code

# Phase 3: fill OpenMetadata (needs `just up-gov`): Trino metadata, dbt docs and lineage, raw files
catalog:
    {{core}} exec -T -w /work/dbt tools dbt docs generate --quiet
    {{dc}} --profile ingest run --rm om-ingest python openmetadata/catalog.py

# Run MetricFlow in the tools container, e.g. `just mf query --metrics gmv --group-by metric_time__year`
mf *args:
    {{core}} exec -T -w /work/dbt tools mf {{args}}

# Phase 4: build the semantic models, validate MetricFlow, write the metric tables, export Ossie YAML
semantic:
    {{core}} exec -T -w /work/dbt tools dbt build --select models/semantic
    {{core}} exec -T -w /work/dbt tools mf validate-configs
    {{core}} exec -T tools python scripts/semantic/metric_tables.py
    {{core}} exec -T -w /work/dbt tools ossie-dbt msi-to-ossie -i target/semantic_manifest.json -o /work/semantic/olist.ossie.yaml --model-name olist

# Phase 4: set up Superset's connection, datasets, charts and dashboard (needs `just up-semantic`)
superset:
    {{core}} exec -T tools python scripts/bi/superset_setup.py

# Phase 4 exit check: reference values from MetricFlow, the metric tables (Trino, DuckDB) and Superset
metrics-check:
    {{core}} exec -T tools python scripts/checks/metrics_check.py

# Phase 5: write the generated ontology files (SKOS vocabularies, metrics.ttl, R2RML, summary.md),
# then (re)start Ontop with them
ontology:
    {{core}} exec -T tools python scripts/ontology/build.py
    {{ont}} build ontop
    {{ont}} run --rm --no-deps --user root ontop ontop mapping to-r2rml -i /ontology/mappings/olist.obda -o /ontology/build/olist.r2rml.ttl -t /ontology/olist.ttl -l /ontology/mappings/lenses.json -p /tmp/trino.properties
    {{core}} exec -T tools python scripts/ontology/r2rml.py
    {{core}} exec -T tools python scripts/ontology/summary.py
    {{ont}} up -d --wait --force-recreate ontop

# Phase 5: Turtle files parse; SHACL shapes accept the valid test graph and catch every planted fault (no stack needed)
shapes-test:
    {{core}} exec -T tools python scripts/ontology/shapes_test.py

# Phase 5 exit check: shape tests, trap questions in SPARQL, SHACL on one month of data (needs `just up-ontology`)
ontology-check: shapes-test
    {{core}} exec -T tools python scripts/ontology/check.py

# Phase 6: write what the model sees in each condition (experiment/contexts/A.md, B.md, C.md)
experiment-context:
    {{core}} exec -T tools python scripts/experiment/context.py

# Phase 6: call each tool directly (run_sql as ai, query_metric, run_sparql), no model involved
experiment-smoke:
    {{core}} exec -T tools python scripts/experiment/tools_smoke.py

# Phase 6: run every question's gold SQL and print the gold answers, for review
experiment-gold questions="experiment/questions.yaml":
    {{core}} exec -T tools python scripts/experiment/gold.py /work/{{questions}}

# Phase 6: a local model in Ollama on the host, from experiment/ollama/<name>.Modelfile
# (gpt-oss-lab for `--model local`)
experiment-ollama name="gpt-oss-lab":
    ollama create {{name}} -f experiment/ollama/{{name}}.Modelfile

# Phase 6: test the harness and a model's tool calling on two placeholder questions (1 repeat; model: a key of experiment/models.yaml)
experiment-dryrun model="strong":
    $v = git describe --tags --always --dirty; {{core}} exec -T -e LAYERS_VERSION=$v tools python scripts/experiment/harness.py --model {{model}} --questions /work/experiment/questions-dryrun.yaml --repeats 1

# Phase 6: run the experiment for one model (needs `just up-ontology`), e.g. `just experiment small --only q01`
experiment model="strong" *args:
    $v = git describe --tags --always --dirty; {{core}} exec -T -e LAYERS_VERSION=$v tools python scripts/experiment/harness.py --model {{model}} {{args}}

# Phase 6: score a batch's stored answers again with the current scorer (no model calls), e.g. `just experiment-rescore <batch> --dry-run`
experiment-rescore batch *args:
    {{core}} exec -T tools python scripts/experiment/rescore.py --batch {{batch}} {{args}}

# Phase 6: comparison table from the results (latest batch of each model) into experiment/report.md
experiment-report *args:
    {{core}} exec -T tools python scripts/experiment/report.py {{args}}

# Phase 7: what Databricks Free Edition allows (login, SQL, catalog, Iceberg, metric views, volume, Git folder)
databricks-day-one:
    {{core}} exec -T tools python scripts/databricks/day_one.py

# Phase 7: create the lakehouse catalog and schemas, upload the Olist CSVs to its volume (after `just download`)
databricks-upload:
    {{core}} exec -T tools python scripts/databricks/upload.py

# Phase 7: run dbt against Databricks (target databricks, output in dbt/target-databricks), e.g. `just dbt-databricks build`
dbt-databricks *args:
    $p = {{core}} exec -T tools python scripts/databricks/http_path.py; if ($LASTEXITCODE -ne 0) { exit 1 }; {{core}} exec -T -e DATABRICKS_HTTP_PATH=$p -w /work/dbt tools dbt {{args}} --target databricks --target-path target-databricks

# Phase 7: the metric tables in lakehouse.metrics, from MetricFlow's Databricks SQL (after `just dbt-databricks build`)
databricks-metrics:
    {{core}} exec -T tools python scripts/semantic/metric_tables.py --platform databricks

# Phase 7: Unity Catalog metric views generated from the MetricFlow semantic models (lakehouse.metrics.mv_*)
databricks-metric-views *args:
    {{core}} exec -T tools python scripts/semantic/metric_views.py {{args}}

# Phase 7: service principals for analyst, bi and ai, with the Unity Catalog grants of the local roles (safe to re-run)
databricks-grants:
    {{core}} exec -T tools python scripts/databricks/grants.py

# Phase 7 check: each role reads its schemas on Databricks and nothing else, and cannot write
databricks-access-check:
    {{core}} exec -T tools python scripts/databricks/access_check.py

# Phase 7: (re)start Ontop over Databricks (SPARQL at http://localhost:8082/sparql), same ontology and mapping as `just ontology`
databricks-ontop:
    @$env:DATABRICKS_HTTP_PATH = {{core}} exec -T tools python scripts/databricks/http_path.py; if ($LASTEXITCODE -ne 0) { exit 1 }; $id, $secret = ({{core}} exec -T tools python scripts/databricks/role_secret.py analyst 604800) -split ' '; if ($LASTEXITCODE -ne 0) { exit 1 }; $env:DATABRICKS_ONTOP_CLIENT_ID = $id; $env:DATABRICKS_ONTOP_CLIENT_SECRET = $secret; 'Ontop logs in as lakehouse-analyst (secret valid 7 days; rerun to renew)'; {{dc}} --profile databricks up -d --build --wait --force-recreate ontop-databricks

# Phase 7: the ontology checks (SPARQL reference values, SHACL on a month) against Ontop over Databricks
databricks-ontology-check:
    {{core}} exec -T tools python scripts/ontology/check.py --endpoint http://ontop-databricks:8080/sparql

# Phase 7 (optional): a Genie space over the metric views, with instructions generated from the semantic models
databricks-genie *args:
    {{core}} exec -T tools python scripts/databricks/genie.py {{args}}

# Phase 7 (optional): the ten experiment questions to the Genie space with gold tables, scored like the experiment (needs `just up`)
databricks-genie-experiment *args:
    {{core}} exec -T tools python scripts/databricks/genie_experiment.py {{args}}

# Phase 7 (optional): ask the Genie space the reference questions and compare its answers, e.g. `just databricks-genie-check --repeats 3`
databricks-genie-check *args:
    {{core}} exec -T tools python scripts/databricks/genie.py --ask {{args}}

# Phase 7 check: Databricks holds the same data as the local lakehouse (row counts, gold sums, reference values, Iceberg)
databricks-check:
    {{core}} exec -T tools python scripts/databricks/check.py

# Phase 7: run the Databricks CLI in the tools container, e.g. `just databricks bundle summary`
databricks *args:
    {{core}} exec -T -w /work/databricks tools databricks {{args}}

# Phase 7: deploy the bundle (databricks/databricks.yml) to the workspace
databricks-deploy:
    {{core}} exec -T -w /work/databricks tools databricks bundle deploy

# Phase 7: deploy, then run the whole job in the workspace (bronze, then dbt build on the SQL warehouse)
databricks-run: databricks-deploy
    {{core}} exec -T -w /work/databricks tools databricks bundle run lakehouse

# Phase 7: deploy, then run the job's bronze task (the CSVs on the volume into lakehouse.bronze)
databricks-bronze: databricks-deploy
    {{core}} exec -T -w /work/databricks tools databricks bundle run lakehouse --only bronze

# Report: capture OpenMetadata and Superset screenshots into docs/report/img (needs up-gov and up-semantic)
report-screenshots *names:
    {{dc}} --profile report run --rm --build screenshots python /work/report/screenshots.py {{names}}

# Install the Git pre-commit hook: parses the ontology files and runs the shape tests (uv, no stack needed)
hooks:
    @Copy-Item -Force scripts/hooks/pre-commit .git/hooks/pre-commit; 'Installed .git/hooks/pre-commit'

# Interactive SQL shells. `just trino` logs in as engineer; `just trino analyst`, `just trino superset` or `just trino ontop` as those users.
trino user="engineer":
    @$e = Get-Content .env | ConvertFrom-StringData; $cat = @{ engineer = 'lake_engineer'; analyst = 'lake_analyst'; superset = 'lake_bi'; ontop = 'lake_analyst'; ai = 'lake_ai' }['{{user}}']; {{core}} exec -e TRINO_PASSWORD=$($e['TRINO_{{uppercase(user)}}_PASSWORD']) trino trino --server https://localhost:8443 --truststore-path /etc/trino/auth/trino.crt --user {{user}} --password --catalog $cat

spark-sql:
    {{core}} exec spark /opt/spark/bin/spark-sql

duckdb:
    {{core}} exec tools python

# Memory use per container
mem:
    docker stats --no-stream --format "table {{"{{"}}.Name{{"}}"}}\t{{"{{"}}.MemUsage{{"}}"}}"
