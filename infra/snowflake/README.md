# Snowflake trial bootstrap

The trial starts when the account is created and lasts 30 days or until its
free usage balance runs out. Sign up only when ready to run the warehouse work.
Record the trial's start and end dates privately. Do not add a payment method
or upgrade the account for this portfolio project.

## Setup

1. Open the [official trial signup](https://signup.snowflake.com/) and create
   the account with your own email. Choose **AWS**, **US East (N. Virginia,
   `us-east-1`)**, and **Standard** edition if those options are offered. The
   S3 raw bucket is in `us-east-1`; matching cloud and region avoids
   cross-region transfer for the planned load. Confirm the activation email,
   sign in to Snowsight, and record the actual Snowflake region and trial dates.
2. [Install Snowflake CLI](https://docs.snowflake.com/en/developer-guide/snowflake-cli/installation/installation)
   and [configure a named connection](https://docs.snowflake.com/en/developer-guide/snowflake-cli/connecting/configure-connections)
   for this account (take a look at ~/.snowflake/config.toml if it was previously configured). Also, get the account info on Snowflake image
   icon -> Connect a tool to Snowflake -> Config file. Keep credentials in Snowflake
   CLI's user configuration or environment, outside this repository. Use an account administrator user.
   For example, call the connection `b3-market-trial`. Set its `account` to
   the organization-account identifier shown by Snowflake's connection setup,
   or use the exact account locator with required region and cloud segments.
   A bare locator can point the CLI at the wrong host. Verify the connection
   before running the bootstrap:

   ```bash
   snow connection test -c b3-market-trial
   ```
3. From the repository root, run:

   ```bash
   bash scripts/bootstrap_snowflake.sh b3-market-trial
   ```

   The runner executes [`bootstrap.sql`](bootstrap.sql),
   [`bronze.sql`](bronze.sql), and
   [`swing_strategy.sql`](swing_strategy.sql), and
   [`swing_trade_signal.sql`](swing_trade_signal.sql) as `ACCOUNTADMIN`.
   This creates `B3_MARKET_WH` as an X-Small standard warehouse, initially
   suspended, with a 60-second auto-suspend and a 300-credit monthly resource
   monitor. It also creates the bronze tables, the Silver quote-observation
   table, and `B3_MARKET_INGEST_ROLE`.
   The monitor notifies at 50%, suspends at 80%, and immediately suspends at
   90% of quota.
4. Inspect the `SHOW WAREHOUSES` and `SHOW RESOURCE MONITORS` results from the
   script. On a new account, confirm the warehouse is suspended, its size is
   `X-Small`, its auto-suspend is 60 seconds, and `B3_MARKET_MONITOR` is
   assigned. Confirm the monitor quota, frequency, and triggers. Enable email
   notifications in Snowsight preferences and verify the account email.
5. Check the trial balance in Snowsight before and after running workloads.
   Resource monitors cover user-managed warehouses, not serverless features or
   storage. Keep these outside the MVP unless their cost is separately tracked.

## Rebuild existing COTAHIST bronze tables

The lossless field-level COTAHIST schema is a destructive replacement of the
previous bronze tables. After confirming the raw archives are retained in S3,
run this one-time migration as `ACCOUNTADMIN`, rerun `bronze.sql` to create the
new tables, then reload the archives through the Airflow backfill DAG:

```bash
snow sql --connection b3-market-trial \
  --filename infra/snowflake/bronze.sql \
  --local-only --enable-templating NONE
```

The migration drops both COTAHIST bronze tables and their existing rows before
recreating them with S3 bucket, key, version identity, exact source text, and
untrimmed fixed-width fields. Normal bootstrap reruns remain non-destructive.

## Swing strategy selection history

`swing_strategy.sql` creates two Gold tables for `swing_strategy_selection`:
`SWING_STRATEGY_HISTORY` stores every distinct winning strategy and parameter
set per ticker, while `SWING_STRATEGY_PROCESSING_WATERMARK` records the most
recent market date evaluated for each ticker. The DAG preserves historical
rows and changes `IS_LATEST` only while inserting a new version. A later run
with the same strategy and canonical parameters only advances the watermark;
it does not overwrite the history row's profits or processing timestamp.

The strategy column is constrained to the six implemented strategy identifiers.
The `PARAMETERS` variant stores the canonical parameter object. Snowflake
standard-table primary keys are informational, so the DAG is the only writer
and validates its current-row and watermark invariants inside its transaction.

To add these tables to an existing account without rerunning the bootstrap,
run as `ACCOUNTADMIN`:

```bash
snow sql --connection b3-market-trial \
  --filename infra/snowflake/swing_strategy.sql \
  --local-only --enable-templating NONE
```

## Swing trade signals

`swing_trade_signal.sql` creates `SWING_TRADE_SIGNAL` for the
`swing_trade_signal` DAG. A row represents a close-based entry signal, not a
filled trade: its candidate entry can only be checked at the following trading
session's open. Each row contains the signal-close price and the initial stop
calculated from the completed signal bar.

Signals are retained per Airflow run. A retry deletes and replaces only the
rows with its own `DAG_RUN_ID` within one transaction, preserving outputs from
earlier runs. The table's primary key is descriptive on Snowflake standard
tables; the DAG remains the sole writer and validates the selected rows before
it writes.

To add the table to an existing account, run as `ACCOUNTADMIN`:

```bash
snow sql --connection b3-market-trial \
  --filename infra/snowflake/swing_trade_signal.sql \
  --local-only --enable-templating NONE
```

`swing_trade_telegram_report` also requires `SWING_TRADE_SIGNAL_RUN`. This
records every completed signal evaluation, including those with zero
candidates, so reports cannot mistake an earlier nonempty run for a newer
empty one. Apply it before deploying the updated `swing_trade_signal` DAG:

```bash
snow sql --connection b3-market-trial \
  --filename infra/snowflake/swing_trade_signal_run.sql \
  --local-only --enable-templating NONE
```

Existing signal rows do not have a corresponding run record. To produce a
historical Telegram report, rerun `swing_trade_signal` for that signal date
after applying this migration. The report joins signal and Itaú quote records
only when their Snowflake ticker values are exactly equal; it does not alter
ticker suffixes.

## Itaú fractional quote observations

`bootstrap.sql` creates the Silver
`ITAU_FRACTIONAL_QUOTE` table used by `itau_fractional_quote`. Each row is one
source observation from a DAG run, containing only the verified fractional
ticker, the displayed current price, source URL, and collection/load times. It
does not represent an order, fill, opening price, or source trade timestamp.

The ingestion role receives only `SELECT`, `INSERT`, and `DELETE` on this
table. The DAG deletes and replaces rows for its own `DAG_RUN_ID` inside one
transaction when it retries, preserving results from earlier runs.

To add the table to an existing account, rerun `bootstrap.sql` as
`ACCOUNTADMIN`. This also reapplies the existing warehouse settings and the
resource monitor quota and triggers without resetting the monitor's monthly
start date:

```bash
snow sql --connection b3-market-trial \
  --filename infra/snowflake/bootstrap.sql \
  --local-only --enable-templating NONE
```

## Local Airflow ingestion account

The scheduled loader needs a noninteractive Snowflake service user. Generate an
encrypted RSA private key locally and keep it out of Git:

```bash
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 \
  -aes-256-cbc -out airflow/auth/snowflake_ingest_key.p8
chmod 600 airflow/auth/snowflake_ingest_key.p8
openssl pkey -in airflow/auth/snowflake_ingest_key.p8 -pubout -outform DER \
  | openssl base64 -A
```

The last command prints the **public** key. In Snowflake, as `ACCOUNTADMIN`,
create the service user and substitute that public value:

```sql
CREATE USER IF NOT EXISTS B3_MARKET_INGEST_SVC TYPE = SERVICE
  DEFAULT_ROLE = B3_MARKET_INGEST_ROLE
  DEFAULT_WAREHOUSE = B3_MARKET_WH;
ALTER USER B3_MARKET_INGEST_SVC SET RSA_PUBLIC_KEY = '<public-key-base64>';
GRANT ROLE B3_MARKET_INGEST_ROLE TO USER B3_MARKET_INGEST_SVC;
```

Set the ignored `airflow/.env` connection variable with the service username,
key passphrase, Snowflake account identifier, and absolute private-key path:

```text
AIRFLOW_CONN_B3_MARKET_SNOWFLAKE='{"conn_type":"generic","login":"B3_MARKET_INGEST_SVC","password":"<key-passphrase>","extra":{"account":"<org-account>","private_key_file":"/apps/market/airflow/auth/snowflake_ingest_key.p8"}}'
```

Restrict `airflow/.env` to mode `0600`. It is gitignored. The key and
passphrase must remain available whenever the local Airflow scheduler runs.
The Airflow project never uses the human `ACCOUNTADMIN` connection for loads.

For a replacement account, if Snowflake permits another trial, create a new
named Snowflake CLI connection and run the same command with that connection
name. Running the script does not extend an expired trial. The SQL reapplies
the warehouse settings and the monitor's quota and triggers on reruns. It
preserves the monitor's original monthly start date. Verify the frequency in
the `SHOW RESOURCE MONITORS` output; an unrelated pre-existing monitor with
the same name may have different settings. It does not move data or dbt
objects from an expired account; those need
their own recreation or reload steps in later phases.

## dbt access to existing tables

The Airflow dbt DAG currently uses `B3_MARKET_INGEST_ROLE`. Run the following
as a role authorized to grant privileges, such as `ACCOUNTADMIN`. These grants
allow dbt to access the existing schemas and create model tables:

```sql
GRANT USAGE ON SCHEMA B3_MARKET.SILVER TO ROLE B3_MARKET_INGEST_ROLE;
GRANT CREATE TABLE ON SCHEMA B3_MARKET.SILVER TO ROLE B3_MARKET_INGEST_ROLE;
GRANT USAGE ON SCHEMA B3_MARKET.GOLD TO ROLE B3_MARKET_INGEST_ROLE;
GRANT CREATE TABLE ON SCHEMA B3_MARKET.GOLD TO ROLE B3_MARKET_INGEST_ROLE;
```

If the BRONZE seed already exists and is owned by another role, grant access
for normal seed reloads:

```sql
GRANT SELECT, INSERT, TRUNCATE
  ON TABLE B3_MARKET.BRONZE.ASSET_PEER_GROUP TO ROLE B3_MARKET_INGEST_ROLE;
```

Existing SILVER and GOLD model tables may be owned by `ACCOUNTADMIN`. dbt
needs ownership to replace table models and may need it for incremental schema
changes. Check the current owner and grants before transferring ownership:

```sql
SHOW GRANTS ON TABLE B3_MARKET.SILVER.ASSET_PEER_GROUP;
SHOW GRANTS ON TABLE B3_MARKET.SILVER.DIM_ASSET;
SHOW GRANTS ON TABLE B3_MARKET.SILVER.FCT_COTAHIST_DAILY_BAR;
SHOW GRANTS ON TABLE B3_MARKET.GOLD.FCT_PRICE_TECHNICAL_INDICATOR;
```

If the ingestion role is intended to own these existing tables, an authorized
administrator can transfer them with the commands below. This changes their
owner; `COPY CURRENT GRANTS` retains existing outbound grants. A full refresh
of an existing BRONZE seed can also require ownership, but transferring that
seed is a separate decision.

```sql
GRANT OWNERSHIP ON TABLE B3_MARKET.SILVER.ASSET_PEER_GROUP
  TO ROLE B3_MARKET_INGEST_ROLE COPY CURRENT GRANTS;
GRANT OWNERSHIP ON TABLE B3_MARKET.SILVER.DIM_ASSET
  TO ROLE B3_MARKET_INGEST_ROLE COPY CURRENT GRANTS;
GRANT OWNERSHIP ON TABLE B3_MARKET.SILVER.FCT_COTAHIST_DAILY_BAR
  TO ROLE B3_MARKET_INGEST_ROLE COPY CURRENT GRANTS;
GRANT OWNERSHIP ON TABLE B3_MARKET.GOLD.FCT_PRICE_TECHNICAL_INDICATOR
  TO ROLE B3_MARKET_INGEST_ROLE COPY CURRENT GRANTS;
```

## Teardown

Before the trial ends, record dbt artifacts, documentation, and dashboard
screenshots needed for the portfolio. Then run as `ACCOUNTADMIN`:

```sql
DROP WAREHOUSE IF EXISTS B3_MARKET_WH;
DROP RESOURCE MONITOR IF EXISTS B3_MARKET_MONITOR;
```

Review other project objects created in later phases and remove them when no
longer needed. Confirm the warehouse no longer appears in `SHOW WAREHOUSES`.
Also drop `B3_MARKET` and `B3_MARKET_INGEST_ROLE` when the project no longer
needs the bronze trial data, after exporting any intended evidence.
The portfolio must not rely on a live trial account after its expiration.

## References

- [Snowflake trial accounts](https://docs.snowflake.com/en/user-guide/admin-trial-account)
- [CREATE WAREHOUSE](https://docs.snowflake.com/en/sql-reference/sql/create-warehouse)
- [CREATE RESOURCE MONITOR](https://docs.snowflake.com/en/sql-reference/sql/create-resource-monitor)
- [Resource monitor limits](https://docs.snowflake.com/en/user-guide/resource-monitors)
