"""Manual DAG that verifies the configured B3 failure-alert subscription."""

from __future__ import annotations

import pendulum
from airflow.sdk import dag, task
from airflow.sdk.exceptions import AirflowFailException

from include.alerts import notify_dag_failure
from include.config import DEFAULT_TIME_ZONE


@task(retries=0)
def trigger_test_failure() -> None:
    """Fail intentionally so the DAG failure callback publishes one SNS alert."""
    raise AirflowFailException("Intentional failure to test the B3 SNS subscription")


@dag(
    dag_id="sns_subscription_test",
    description="Manually verify the B3 pipeline SNS failure-alert subscription",
    start_date=pendulum.datetime(2026, 9, 23, tz=DEFAULT_TIME_ZONE),
    schedule=None,
    catchup=False,
    on_failure_callback=notify_dag_failure,
    tags=["alerts", "sns", "test"],
)
def sns_subscription_test() -> None:
    """Build the manual SNS subscription verification DAG."""
    trigger_test_failure()


sns_subscription_test()
