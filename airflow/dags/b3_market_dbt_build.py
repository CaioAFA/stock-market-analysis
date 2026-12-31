"""Manually run the B3 Market dbt project as a Cosmos task graph."""

from __future__ import annotations

import pendulum
from cosmos import DbtDag, ExecutionConfig, ProfileConfig, ProjectConfig, RenderConfig
from cosmos.constants import LoadMode, SourceRenderingBehavior, TestBehavior
from cosmos.operators.local import DbtTestLocalOperator
from cosmos.profiles import SnowflakeEncryptedPrivateKeyFilePemProfileMapping

from include.alerts import notify_dag_failure
from include.config import SNOWFLAKE_CONN_ID, SNOWFLAKE_DATABASE


DBT_PROJECT_PATH = "/opt/airflow/dbt"
DBT_MANIFEST_PATH = f"{DBT_PROJECT_PATH}/target/manifest.json"
DBT_EXECUTABLE_PATH = "/usr/local/bin/dbt"


def dbt_profile_config() -> ProfileConfig:
    """Map the shared Airflow Snowflake connection to a dbt profile."""
    return ProfileConfig(
        profile_name="b3_market",
        target_name="production",
        profile_mapping=SnowflakeEncryptedPrivateKeyFilePemProfileMapping(
            conn_id=SNOWFLAKE_CONN_ID,
            profile_args={
                "database": SNOWFLAKE_DATABASE,
                "schema": "SILVER",
                "warehouse": "B3_MARKET_WH",
                # "role": "B3_MARKET_DBT_ROLE",
                "role": "B3_MARKET_INGEST_ROLE",
                "threads": 4,
            },
        ),
    )


PROFILE_CONFIG = dbt_profile_config()
EXECUTION_CONFIG = ExecutionConfig(dbt_executable_path=DBT_EXECUTABLE_PATH)

dbt_build = DbtDag(
    dag_id="b3_market_dbt_build",
    description="Build B3 Market dbt models and their tests",
    start_date=pendulum.datetime(2025, 1, 1, tz="America/Sao_Paulo"),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    on_failure_callback=notify_dag_failure,
    tags=["b3", "dbt", "cosmos"],
    project_config=ProjectConfig(
        dbt_project_path=DBT_PROJECT_PATH,
        manifest_path=DBT_MANIFEST_PATH,
        install_dbt_deps=False,
    ),
    profile_config=PROFILE_CONFIG,
    execution_config=EXECUTION_CONFIG,
    render_config=RenderConfig(
        load_method=LoadMode.DBT_MANIFEST,
        test_behavior=TestBehavior.AFTER_EACH,
        source_rendering_behavior=SourceRenderingBehavior.WITH_TESTS_OR_FRESHNESS,
        should_detach_multiple_parents_tests=True,
        # These singular macro tests have no dbt parents. Run each as a direct
        # Cosmos operator below so they remain visible instead of being omitted.
        exclude=[
            "path:tests/technical_indicators_linear_unit.sql",
            "path:tests/technical_indicators_step_unit.sql",
        ],
    ),
    operator_args={"retries": 0, "install_deps": False},
)

for test_name in ("technical_indicators_linear_unit", "technical_indicators_step_unit"):
    DbtTestLocalOperator(
        dag=dbt_build,
        task_id=test_name,
        project_dir=DBT_PROJECT_PATH,
        profile_config=PROFILE_CONFIG,
        dbt_executable_path=DBT_EXECUTABLE_PATH,
        dbt_cmd_flags=["--select", f"path:tests/{test_name}.sql"],
        install_deps=False,
        retries=0,
    )
