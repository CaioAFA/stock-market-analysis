# B3 Market Airflow

This project runs Apache Airflow 3 in Docker Compose. PostgreSQL stores the
Airflow metadata database; SQLite and Astro standalone are no longer used.
The stack is intended to run continuously on one trusted host.

## First-time setup

Install Docker Engine with Docker Compose v2 and give Docker at least 4 GB of
memory. Copy `.env.example` to the ignored `.env`, then set every required
value. Keep `.env`, `auth/`, and host AWS credentials out of Git.

```bash
cp .env.example .env
openssl rand -hex 32                 # POSTGRES_PASSWORD
openssl rand -base64 32 | tr '+/' '-_' # AIRFLOW_FERNET_KEY
openssl rand -hex 32                 # AIRFLOW_INTERNAL_API_SECRET_KEY
openssl rand -hex 32                 # AIRFLOW_API_AUTH_JWT_SECRET
id -u                                # AIRFLOW_UID
```

Set `AWS_CONFIG_DIR` to the absolute host directory containing your AWS
`config`, `credentials`, and SSO cache files (normally `$HOME/.aws`). Set
`AWS_PROFILE` to the configured profile. Renew its credentials on the host
before they expire:

```bash
aws sso login --profile "$AWS_PROFILE"
```

Place the Snowflake private key in the ignored `auth/` directory. In
`AIRFLOW_CONN_SNOWFLAKE` URI or JSON value, set `private_key_file` to the
matching container path, for example `/opt/airflow/auth/snowflake_ingest.p8`.
Airflow resolves the
`Snowflake` connection directly from this environment variable; the initializer
creates the `b3_snowflake_ingest` pool.

## Start and stop

Build, migrate the metadata database, configure the Airflow administrator, and
start the services:

```bash
docker compose up -d --build
docker compose ps
```

Open the UI at <http://127.0.0.1:8080> and sign in with
`AIRFLOW_ADMIN_USERNAME`. Airflow generates the password once and stores it in
the persistent `airflow_auth` volume; retrieve it with:

```bash
docker compose exec airflow-api-server cat /opt/airflow/auth-state/passwords.json
```

The port is host-local; use an SSH tunnel to access it from another machine.
Airflow's bundled Simple Auth Manager is suitable only for this host-local,
trusted-user deployment. Add a production auth manager before exposing the UI.

Stop services without deleting run history, connections, variables, or logs:

```bash
docker compose down
```

Start an already-built stack again:

```bash
docker compose up -d
```

The `dags/` and `include/` directories are mounted read-only into every Airflow
service. DAG edits are picked up by the DAG processor without rebuilding the
image. After an `include/` helper edit, restart the scheduler and DAG processor
to reload the shared module:

```bash
docker compose restart airflow-scheduler airflow-dag-processor
```

Rebuild and recreate the Airflow services only after a dependency or Dockerfile
change:

```bash
docker compose up -d --build
```

Useful operational commands:

```bash
docker compose logs -f airflow-scheduler
docker compose logs -f airflow-dag-processor
docker compose run --rm airflow-cli dags list
```

Do not use a host-installed `airflow` executable. It can point at an unrelated
SQLite database. Always run administration and backfills through `airflow-cli`.

## Backfill COTAHIST

Run the normal stack first, then create the backfill through the Compose CLI
service:

```bash
docker compose run --rm airflow-cli backfill create \
  --dag-id b3_cotahist_daily \
  --from-date 2025-01-01 \
  --to-date 2026-11-05 \
  --max-active-runs 1 \
  --reprocess-behavior completed
```

The daily DAG starts at 20:00 São Paulo time on weekdays and skips B3 holidays.
It writes immutable B3 source archives to S3, then loads and reconciles their
raw lines in Snowflake bronze. Backfills use the same behavior.

## Data persistence and recovery

`docker compose down` preserves the `postgres_data`, `airflow_logs`, and
`airflow_auth` named volumes. To back up metadata, run:

```bash
docker compose exec -T postgres pg_dump -U airflow airflow > airflow-metadata.sql
```

Restore only after stopping the Airflow services and confirming the target
database and backup file. Leave `postgres` running for the restore command:

```bash
docker compose exec -T postgres psql -U airflow -d airflow < airflow-metadata.sql
```

To deliberately erase all Airflow metadata and logs, stop the stack and remove
its volumes. This cannot be undone without a backup:

```bash
docker compose down --volumes
```

## Checks

Run unit tests from the repository root:

```bash
PYTHONPATH=airflow airflow/.venv/bin/python -m pytest -q airflow/tests
```

For Compose validation and in-container DAG parsing:

```bash
docker compose config --quiet
docker compose run --rm airflow-cli dags list
```
