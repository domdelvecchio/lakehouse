# Local lakehouse lab. Run `just` to list recipes.
set windows-shell := ["powershell.exe", "-NoLogo", "-NoProfile", "-Command"]

dc := "docker compose --env-file compose/versions.env --env-file .env -f compose/docker-compose.yml"
core := dc + " --profile core"

default:
    @just --list

# Create .env with random secrets (once) and the data folder
init:
    @if (-not (Test-Path .env)) { $r = { -join ((48..57 + 97..122) | Get-Random -Count 24 | ForEach-Object { [char]$_ }) }; (Get-Content .env.example) -replace 'change-me-s3', (& $r) -replace 'change-me-db', (& $r) -replace 'change-me-root', (& $r) | Set-Content -Encoding ascii .env; 'Created .env' } else { '.env already exists' }
    @New-Item -ItemType Directory -Force data | Out-Null

# Start the core stack and wait until it is healthy
up: init
    {{core}} up -d --build --wait

# Stop the stack, keep data
down:
    {{core}} down

# Stop the stack and delete all data volumes
nuke:
    {{core}} down -v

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
    @$f = New-TemporaryFile; try { {{core}} exec -T tools python scripts/smoke/vend.py bronze smoke | Set-Content -Encoding ascii $f; docker run --rm --network lakehouse_default --env-file $f -v "${PWD}/scripts/smoke:/s:ro" --entrypoint /bin/sh amazon/aws-cli:2.44.5 /s/vended_scope_check.sh lake/bronze/smoke; $code = $LASTEXITCODE } finally { Remove-Item $f }; exit $code

# Interactive SQL shells
trino:
    {{core}} exec trino trino --catalog lake

spark-sql:
    {{core}} exec spark /opt/spark/bin/spark-sql

duckdb:
    {{core}} exec tools python

# Memory use per container
mem:
    docker stats --no-stream --format "table {{"{{"}}.Name{{"}}"}}\t{{"{{"}}.MemUsage{{"}}"}}"
