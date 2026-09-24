# B3 Market Airflow project

This is the Astro CLI project for B3 data orchestration. It uses Astro Runtime
`3.3-7` and keeps DAGs in `dags/`. `requirements.txt` and `packages.txt` are
reserved for dependencies needed by the DAGs.

From this directory, run `astro dev start --standalone` to start a local
Airflow instance without Docker. Use `astro dev parse --standalone` after DAGs
are added, and `astro dev stop --standalone` to stop it. Standalone mode uses a
local SQLite metadata database for development; it does not mirror the managed
Astro deployment's metadata or executor.

When the pipeline is ready for a time-limited hosted demonstration, create an
Astro deployment in the Astronomer UI, run `astro login`, then run `astro deploy`
from this directory. Configure AWS and Snowflake connections in Astro rather
than committing credentials here. The hosted trial should start only when the
DAGs and tests are ready.

## COTAHIST DAGs

`b3_cotahist_daily` and `b3_cotahist_backfill` are manually triggered workflow
structures. The daily DAG requires run configuration such as
`{"trade_date": "2026-09-01"}`. The backfill DAG requires
`{"start_date": "2025-09-01", "end_date": "2026-09-01"}`.

The daily DAG downloads a B3 ZIP, validates the complete TXT structure, and
writes the original ZIP plus a JSON manifest to S3. Set `B3_RAW_BUCKET` to the
private raw bucket name and provide AWS credentials through the normal runtime
credential chain. `B3_COTAHIST_STAGING_DIR` defaults to `/tmp/b3-cotahist`.
Download and validation currently use a local path shared by their tasks;
configure shared staging or combine those steps before deploying to managed
workers. Restart Astro after changing `requirements.txt` so `boto3` is installed.

Backfill archive selection, Snowflake bronze loading, reconciliation, failure
alerting, and publication-aware scheduling still fail explicitly or remain
disabled. Do not treat either DAG as an operating pipeline yet. XCom contains
only paths and small metadata, never ZIP contents. The B3 direct download URL
is isolated in `include/cotahist_raw.py` because B3 may change it.
