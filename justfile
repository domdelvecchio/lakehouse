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
