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

## dbt Cosmos DAG

`b3_market_dbt_build` is a manually triggered Cosmos DAG. It renders the dbt
resource graph as individual model and test tasks and uses the dbt Fusion 2.0.14
binary packaged in the Airflow image. The Docker build installs locked dbt
packages and writes `manifest.json`; the DAG reads that artifact during parsing
instead of running dbt in the scheduler.

The DAG reuses the `Snowflake` Airflow connection and its account, login,
private key file, and key passphrase used by COTAHIST ingestion. Its dbt
profile selects `B3_MARKET_INGEST_ROLE`, database `B3_MARKET`, warehouse
`B3_MARKET_WH`, and target schema `SILVER`.

The dbt role needs `USAGE` on the warehouse and database; `USAGE` and create/
write privileges in `BRONZE`, `SILVER`, and `GOLD`; and `SELECT` on
`B3_MARKET.BRONZE.COTAHIST_LINE`. Grant these privileges before triggering the
DAG. See the [Snowflake guide](../infra/snowflake/README.md#dbt-access-to-existing-tables)
for the grants and ownership checks for existing tables.

Rebuild after any dbt project, package lock, Cosmos, or dbt Fusion version
change:

```bash
docker compose up -d --build
```

The two macro-only technical-indicator tests have no dbt dependencies, so the
DAG includes one explicit Cosmos task for each. They are excluded from the
rendered graph to ensure each test runs once.

## Swing strategy research DAG

`swing_strategy_research` is a manually triggered research workflow. Supply a
`trade_date` in `YYYY-MM-DD` format in the DAG run configuration. It reads the
preceding three years of gold indicator data and writes the notebook's ranking
and interactive trade reports under `/opt/airflow/logs/swing_research/<date>`
on the persistent Airflow logs volume. It requires pandas and Plotly in the
Airflow image and Snowflake read access to the gold indicator model.

This preserves the notebook's existing profit ranking, which excludes idle-cash
returns from the ranking itself. Daily orchestration, cash-inclusive ranking,
and Telegram trade alerts are future work. COTAHIST prices are unadjusted;
validate corporate-action handling before publishing performance comparisons.
The notebooks remain available for investigation.

## Swing strategy selection DAG

`swing_strategy_selection` is the initial two-task version of the daily
strategy workflow. It is manually triggered after the dbt build. Supply a
`trade_date` in `YYYY-MM-DD` format in the DAG run configuration.

`get_data` selects every ticker with a Gold indicator bar on that date and
retrieves its preceding three years of OHLC and indicator data from Snowflake.
It writes the frame atomically to a run-specific file in the shared Airflow
logs volume and passes only the file reference, date, and row counts in XCom.
`calculate_best_strategy` reads that trusted handoff and logs the top strategy
and reward/risk parameter for each ticker.

The ranking uses realized account profit with the existing 10% annual
daily-liquidity return applied while the strategy is flat. The notebooks and
the separate `swing_strategy_research` reporting DAG remain available for
debugging. This DAG does not schedule itself, persist results, or send alerts.
Rebuild the Airflow image after pulling this change so task execution has the
pandas and Plotly dependencies declared in `requirements.txt`.

## Itaú Corretora fractional quote DAG

`itau_fractional_quote` collects the current
fractional-market price only. It reads current strategy-selection tickers,
adds the fractional `F` suffix, and validates that Itaú's fractional section
returns that exact ticker before it stores the displayed price in Snowflake
Silver. The record includes the source URL and collection time, but no opening,
daily range, volume, raw HTML, or execution data. A retry atomically replaces
that run's rows. It does not place trades or track actual fills.

`infra/snowflake/bootstrap.sql` provisions the table and ingestion-role grants.
The DAG uses the existing Snowflake connection. Its registered timetable
schedules two runs per B3 equities session, 20 minutes after the regular open
and closing auction, in the São Paulo time zone. Normally these are 10:20 and
18:20; during the
U.S. daylight-saving period the assumed closing run is 17:20. On 2027-02-10,
Ash Wednesday, the opening run is 13:20. Weekends and checked B3 holidays are
skipped, catchup is disabled, and scheduling fails closed beyond the checked
trading calendar ending in 2027. B3 has not yet confirmed the seasonal 2027
closing schedule; review it against B3's circular when published. The price
source's freshness is not established. Existing Compose containers must be
recreated to pick up the plugins mount; restarting them alone does not add it.
Before enabling the DAG, run from the `airflow` directory:

```bash
docker compose up -d --no-deps --force-recreate airflow-api-server airflow-scheduler airflow-dag-processor airflow-triggerer
```

For deployments using image contents rather than the Compose bind mounts,
rebuild and redeploy the Airflow image with the plugin included.

## Swing trade Telegram report DAG

`swing_trade_telegram_report` is manually triggered after both
`swing_trade_signal` and `itau_fractional_quote` have completed. Its optional
`reference_date` run configuration is an ISO date (`YYYY-MM-DD`); when absent,
the DAG uses today in the São Paulo time zone. It sends nothing when that
reference date is not a checked B3 trading day.

The report evaluates the latest completed signal batch for the previous B3
trading day and uses the latest Itaú quote collected on `reference_date`. It
joins data only on the exact ticker text stored in Snowflake; it does not add
or remove a fractional `F` suffix. A nonmatching or missing quote is reported
as unavailable rather than classified as an entry. The quote timestamp is
included because a snapshot above the stop does not prove the stop was not
crossed earlier.

If no completed signal run is recorded for the previous trading day, the DAG
sends a notice identifying the missing date instead of a trade report. A
completed run with no candidates still produces the empty report sections.

The DAG sends headers for above-stop candidates, at-or-below-stop candidates,
and unavailable quotes, followed by a message and chart for each candidate.
Telegram delivery has no automatic retry because a timeout can leave delivery
uncertain; manually rerunning can send duplicates. It requires the existing
`TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` configuration described below.

For a historical report, run `swing_trade_signal` for the relevant previous
trading date first, then ensure Itaú quote observations exist for the selected
`reference_date`. Rerunning the signal DAG uses the selections available at
rerun time and may not reproduce an earlier historical selection.

## Telegram ChatGPT link DAG

`telegram_chatgpt_link` is a manually triggered DAG with one task. It sends a
sample message containing a visible ChatGPT prompt and an **Analyze** link to
`https://chatgpt.com/?q=...` in a private Telegram chat. The same HTTPS
link can be opened on Android, Windows, and Linux; the device decides whether
to use the ChatGPT app or a browser. The `q` parameter is not a guaranteed
public API, so the visible prompt is the fallback.

Create a bot with [@BotFather](https://t.me/BotFather), copy its token, then
open a private chat with the bot and send `/start`. To find the chat ID, send a
message to the bot and run this locally after setting `TELEGRAM_BOT_TOKEN`:

```bash
curl -sS "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/getUpdates"
```

Find the private chat's `message.chat.id` in the response. Set both values in
the ignored `.env` file:

```dotenv
TELEGRAM_BOT_TOKEN=replace-with-the-token-from-botfather
TELEGRAM_CHAT_ID=replace-with-the-private-chat-id
```

Recreate the Compose services so they receive the new environment values, then
trigger the DAG from the UI or CLI:

```bash
docker compose up -d --force-recreate
docker compose run --rm airflow-cli dags trigger telegram_chatgpt_link
```

The task has no automatic retries and uses a 15-second API timeout. A timeout
can leave delivery uncertain, so manually rerunning the DAG may send a
duplicate message. Do not trigger it until both Telegram values are configured.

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
