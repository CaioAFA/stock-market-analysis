"""Send one SNS message when a local pipeline DAG run fails."""

from __future__ import annotations

import logging
from typing import Any

from include.config import alert_topic_arn, aws_region

LOGGER = logging.getLogger(__name__)


def notify_dag_failure(context: dict[str, Any]) -> None:
    """Publish one SNS alert for a failed DAG run when alerting is configured."""
    import boto3

    dag_run = context.get("dag_run")

    if dag_run is None:
        LOGGER.error("DAG failure callback had no dag_run context")
        return

    message = (
        f"B3 pipeline failed\nDAG: {dag_run.dag_id}\nRun: {dag_run.run_id}\n"
        f"Task: {getattr(context.get('task_instance'), 'task_id', 'unknown')}\n"
        f"Exception: {context.get('exception', 'see Airflow task logs')}"
    )

    try:
        LOGGER.info("Publishing SNS failure alert for DAG %s run %s", dag_run.dag_id, dag_run.run_id)
        response = boto3.client("sns", region_name=aws_region()).publish(
            TopicArn=alert_topic_arn(), Subject=f"B3 pipeline failure: {dag_run.dag_id}",
            Message=message[:250_000],
        )
        LOGGER.info(
            "Published SNS failure alert for DAG %s run %s with message ID %s",
            dag_run.dag_id, dag_run.run_id, response.get("MessageId", "unknown"),
        )
    except Exception as e:
        LOGGER.exception(f"Could not publish B3 pipeline failure alert: {e}")
