# B3 Market Airflow project

Astro CLI runs Airflow locally in standalone mode. This project will not be
hosted on managed Astro. From this directory, use `astro dev start --standalone`,
`astro dev parse --standalone`, and `astro dev stop --standalone`. Scheduled runs
happen only while the local Airflow process is running and its AWS/Snowflake
credentials remain valid.

## Local settings

Copy `.env.example` to the ignored `.env` and fill in the private S3 bucket and
SNS topic ARN. `scripts/start_local.sh` loads that file and the ignored
`infra/cloudformation/aws.env.local` profile selection before starting Astro.
Renew the AWS IAM Identity Center login when it expires. No AWS keys or
Snowflake credentials belong in committed files.

The Snowflake loader reads an Airflow connection named `b3_market_snowflake`.
It uses the connection login as the Snowflake service username, the password
as the encrypted private key's passphrase, and two JSON extra fields:
`account` and `private_key_file`. It always uses `B3_MARKET_WH`,
`B3_MARKET.BRONZE`, and `B3_MARKET_INGEST_ROLE`. Create the service user and
key pair as described in [the Snowflake guide](../infra/snowflake/README.md).
Store the key under the ignored `auth/` directory with mode `0600`, or at an
absolute path outside this repository. Restart Astro after changing
`requirements.txt` or its environment.

The `b3_snowflake_ingest` Airflow pool has one slot and serializes bronze loads
across both DAGs. `airflow_settings.yaml` creates it for local development.

## COTAHIST DAGs

`b3_cotahist_daily` starts at 20:00 São Paulo time on weekdays. It skips B3
holidays and waits for the day's ZIP using a rescheduling sensor. It checks
publication every 30 minutes and fails with an SNS alert after 13 hours.
Manually trigger a date with `{"trade_date": "2026-09-01"}`.

Use Airflow's native backfill command for historical ranges. It creates runs
for the daily schedule; the DAG skips B3 holidays:

```bash
airflow backfill create --dag-id b3_cotahist_daily \
  --from-date 2025-10-01 --to-date 2026-10-09 --max-active-runs 1
```

Each archive stays in one task-local download directory through validation and
S3 upload. The bronze task reads the immutable ZIP back from S3 and loads every
numbered TXT line, including header and trailer. It retains exact raw text and
untrimmed fixed-width source fields without numeric conversion, price scaling,
filtering, or deduplication. Reconciliation checks every ordered raw text line
against bronze. XCom contains only small S3 references and counts. Market-data
findings are recorded without filtering bronze.

A failed DAG run publishes one SNS message. The SNS email subscription must be
confirmed before it can deliver. If the local Airflow process is stopped or
its credentials expire, no scheduled collection or alert is guaranteed; rerun
missed dates with Airflow's native backfill command after restoring service.

To verify a confirmed subscription, manually trigger `b3_sns_subscription_test`.
Its only task intentionally fails once, which invokes the normal failure callback
and should send one email alert. Do not retry the task; the DAG disables retries
to keep the test to one notification per run.

## Checks

From the repository root:

```bash
PYTHONPATH=airflow airflow/.venv/bin/python -m pytest -q airflow/tests
cd airflow && astro dev parse --standalone
```

The project intentionally keeps downloaded B3 ZIPs out of Git. The raw/bronze
contract is in [DATA_CONTRACT.md](../infra/snowflake/DATA_CONTRACT.md).
