#!/usr/bin/env bash

set -euo pipefail

airflow db migrate

airflow pools set \
    b3_snowflake_ingest \
    1 \
    "Serialize bronze loads across daily and backfill DAGs"
