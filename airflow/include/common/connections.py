from typing import Any
from airflow.providers.amazon.aws.hooks.s3 import S3Hook

from include.config import SNOWFLAKE_CONN_ID, SNOWFLAKE_DATABASE, SNOWFLAKE_ROLE, SNOWFLAKE_SCHEMA, SNOWFLAKE_WAREHOUSE
import logging


LOGGER = logging.getLogger(__name__)


def s3_connection(client: Any | None = None) -> Any:
    """Return the supplied S3 client or create the configured AWS client."""

    # For custom clients
    if client is not None:
        return client

    return S3Hook(aws_conn_id="S3").get_conn()


def connect_snowflake() -> Any:
    """Open the configured service-user connection to the bronze schema."""
    from airflow.sdk.bases.hook import BaseHook
    import snowflake.connector

    connection = BaseHook.get_connection(SNOWFLAKE_CONN_ID)
    options = connection.extra_dejson
    required = ("account", "private_key_file")
    missing = [name for name in required if not options.get(name)]

    if missing or not connection.login:
        raise ValueError(f"{SNOWFLAKE_CONN_ID} needs login and {', '.join(missing or required)}")

    LOGGER.info("Connecting to Snowflake bronze schema with connection %s", SNOWFLAKE_CONN_ID)

    return snowflake.connector.connect(
        account=options["account"], user=connection.login,
        private_key_file=options["private_key_file"],
        private_key_file_pwd=connection.password or None,
        warehouse=SNOWFLAKE_WAREHOUSE, database=SNOWFLAKE_DATABASE,
        schema=SNOWFLAKE_SCHEMA, role=SNOWFLAKE_ROLE, autocommit=False,
    )


