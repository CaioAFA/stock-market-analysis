"""Runtime settings shared by the local Airflow pipeline."""

from __future__ import annotations

import os
from pathlib import Path


SNOWFLAKE_CONN_ID = "Snowflake"
SNOWFLAKE_WAREHOUSE = "B3_MARKET_WH"

SNOWFLAKE_DATABASE = os.environ.get("MARKET_APP_SNOWFLAKE_DATABASE", None)
if SNOWFLAKE_DATABASE not in {"B3_MARKET", "B3_MARKET_STAGING"}:
    raise ValueError("MARKET_APP_SNOWFLAKE_DATABASE must be set to B3_MARKET or B3_MARKET_STAGING via environment variables")

SNOWFLAKE_SCHEMA = "BRONZE"
SNOWFLAKE_ROLE = "B3_MARKET_INGEST_ROLE"
DEFAULT_TIME_ZONE = "America/Sao_Paulo"


def required_setting(name: str) -> str:
    """Read a required non-blank runtime setting."""
    value = os.environ.get(name, "").strip()

    if not value:
        raise ValueError(f"{name} is required")

    return value


def raw_bucket() -> str:
    """Return the required raw S3 bucket name."""
    return required_setting("B3_RAW_BUCKET")


def alert_topic_arn() -> str:
    """Return the required SNS topic ARN for DAG failure alerts."""
    return required_setting("B3_ALERT_TOPIC_ARN")


def staging_dir() -> Path:
    """Return the local task staging directory."""
    return Path(os.environ.get("B3_COTAHIST_STAGING_DIR", "/tmp/b3-cotahist"))


def aws_region() -> str:
    """Return the AWS region used by the local pipeline."""
    return os.environ.get("B3_AWS_REGION", "us-east-1")
