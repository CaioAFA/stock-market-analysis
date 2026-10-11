#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$project_dir"

if [[ -f infra/cloudformation/aws.env.local ]]; then
  set -a
  source infra/cloudformation/aws.env.local
  set +a
fi
if [[ -f airflow/.env ]]; then
  set -a
  source airflow/.env
  set +a
fi

if ! command -v astro >/dev/null 2>&1; then
  printf 'Astro CLI is required. See README.md for installation guidance.\n' >&2
  exit 127
fi
if ! command -v uv >/dev/null 2>&1; then
  printf 'uv is required for Astro standalone mode. See README.md for installation guidance.\n' >&2
  exit 127
fi

astro_status="$(cd "$project_dir/airflow" && astro dev ps --standalone)"
if [[ "$astro_status" == *"is running"* ]]; then
  printf 'Airflow is already running in Astro standalone mode.\n'
else
  (
    cd "$project_dir/airflow"
    astro dev start --standalone
  )
fi

if ! command -v docker >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
  printf 'Airflow is available through Astro CLI. Docker Engine is unavailable, so Metabase was skipped.\n'
  exit 0
fi

cd "$project_dir"
if [[ ! -f .env ]]; then
  if ! command -v python3 >/dev/null 2>&1; then
    printf 'Python 3 is required to generate a local Metabase password.\n' >&2
    exit 127
  fi
  python3 - <<'PY'
import os
from pathlib import Path
import secrets

path = Path(".env")
with path.open("x") as output:
    os.chmod(path, 0o600)
    output.write(f"METABASE_DB_PASSWORD={secrets.token_hex(24)}\n")
    output.write("METABASE_PORT=3000\n")
PY
  printf 'Created private .env for local Metabase.\n'
fi

docker compose up --detach --wait
printf 'Airflow is available through Astro CLI; Metabase is healthy. Run docker compose ps for its port.\n'
