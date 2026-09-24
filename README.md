# B3 Market Analytics

An educational data engineering project for daily B3 price research. The
planned platform will collect one year of end-of-day quotations for 20 stocks
in five peer groups, compare them with `BOVA11`, and later study price movement
around sourced news. It does not provide investment recommendations.

[PLAN.md](PLAN.md) is the source of truth for scope, validation evidence, and
what remains to be built.

## Current status

| Area | Status |
| --- | --- |
| Universe and source | The 20 stocks, five peer groups, and benchmark are selected. The 2026-09-01 B3 COTAHIST ZIP passed structural, price, record-count, and ticker-coverage checks: 17,785 source detail records and 21 selected cash-market records. |
| AWS raw storage | CloudFormation stack `b3-market-storage` is deployed in `sa-east-1`. Live checks confirmed a private, AES256-encrypted, versioned S3 bucket, lifecycle rules, and a $5 monthly AWS budget with forecasted and actual alerts. The validated original ZIP is stored under its daily trade-date key. |
| Snowflake trial | The trial connection and bootstrap passed live checks on 2026-09-22. `B3_MARKET_WH` is suspended, Standard X-Small, with 60-second auto-suspend and an assigned 5-credit monthly resource monitor. |
| Pipeline and analytics | Astro CLI runs Airflow standalone as a local process. Docker Compose runs Metabase with its own Postgres metadata database. The local startup script and both container health checks passed on 2026-09-23. Daily and backfill DAG structures parse, but their external operations still fail explicitly until implemented. dbt models, dashboards, and CI remain to be built. |

## Planned data flow

```mermaid
flowchart LR
    B3[B3 COTAHIST ZIP] --> S3[S3 raw archive]
    S3 --> B[Snowflake bronze: every source line]
    B --> S[dbt silver]
    S --> G[dbt gold]
    G --> M[Metabase dashboards]
    A[Airflow orchestration] -. schedules and checks .-> B3
    A -. runs .-> L
    A -. runs .-> G
```

Only the B3 validation and S3 raw-storage parts of this flow are live so far.
The [raw and bronze data contract](infra/snowflake/DATA_CONTRACT.md) records the
next implementation step. Bronze will keep every source line; the target price
grain for later models is one end-of-day OHLCV bar per ticker and trading day.
The peer-group mapping and full phase checklist are in [PLAN.md](PLAN.md).

## Run the current tools

### Validate a B3 source archive

Put the original B3 COTAHIST ZIP in `data/cotahist/`, which is gitignored, then
run from the repository root:

```bash
python3 scripts/validate_cotahist.py data/cotahist/COTAHIST_D01092026.ZIP
```

The validator checks ZIP integrity, fixed-width records, header and trailer,
dates, numeric fields, OHLC ranges, and cash-market ticker coverage. It writes
the extracted TXT and selected CSV beside the ZIP. See
[the validator](scripts/validate_cotahist.py) for its exact checks.

### AWS storage

[The AWS guide](infra/cloudformation/README.md) covers IAM Identity Center,
template validation, change-set review, deployment, and the raw key convention.
Local AWS profile selection and notification parameters are gitignored; keep
credentials outside this repository.

### Snowflake trial bootstrap

[The Snowflake guide](infra/snowflake/README.md) covers trial signup, CLI
installation, connection setup, verification, and teardown. Configure a named
connection with Snowflake's organization-account identifier, then run:

```bash
snow connection test -c b3-market-trial
./scripts/bootstrap_snowflake.sh b3-market-trial
```

The script executes [bootstrap.sql](infra/snowflake/bootstrap.sql) as
`ACCOUNTADMIN`. It creates an initially suspended X-Small warehouse with
60-second auto-suspend and a 5-credit monthly resource monitor, then displays
the warehouse and monitor settings for review. The live bootstrap and settings
checks passed on 2026-09-22. A new Snowflake account needs its own CLI
connection, and rerunning the bootstrap does not extend an expired trial or
restore data from it.

### Local Airflow and Metabase

Install Astro CLI and `uv`, then run the startup script from the repository root:

```bash
./scripts/start_local.sh
```

The script starts Airflow through Astro CLI in standalone mode. Airflow is a
local process, so it does not appear in Docker Desktop. Astro reports its UI
address when it starts; the current default is `http://airflow.localhost:6563`.
Run `astro dev ps --standalone` from `airflow/` to check its status and
`astro dev stop --standalone` to stop it. Standalone mode uses a local SQLite
metadata database. See [the Airflow guide](airflow/README.md) for the project
commands and deployment boundary.

When Docker Engine is available, the same script also starts Metabase and its
Postgres metadata database with Compose. On first run it creates a private
`.env` with a random Metabase database password and port 3000. Keep `.env`
while the Postgres volume exists so its password remains consistent.
[`.env.example`](.env.example) lists the current Metabase keys. Metabase is at
`http://localhost:3000` and asks you to create an admin account on first use.
If Docker Engine is unavailable, the script starts Airflow and skips Metabase.

Use `docker compose ps` to check Metabase and Postgres health, and
`docker compose down` to stop those containers while keeping their data.
`docker compose down --volumes` deletes the Metabase metadata database; use it
only when you intend to reset Metabase. On 2026-09-23, the startup script
completed, both containers reported healthy, and Metabase's `/api/health`
returned `{"status":"ok"}`. Airflow's `/api/v2/monitor/health` reported a
healthy metadata database, scheduler, triggerer, and DAG processor.

## Data and cost boundaries

B3 COTAHIST prices are unadjusted for corporate actions. Returns, volatility,
drawdown, and relative-performance figures will not be published until affected
dates are flagged or an adjusted-price model is validated. Keep the full B3
downloaded dataset private unless its redistribution terms are reviewed;
publish code and small fixtures by default.

The AWS stack uses an account-wide $5 monthly budget for alerts. The Snowflake
trial is time-limited, and its resource monitor covers the project warehouse,
not storage or serverless features. The [Snowflake teardown checklist](infra/snowflake/README.md#teardown)
describes how to remove the trial warehouse and monitor after exporting the
portfolio artifacts.
