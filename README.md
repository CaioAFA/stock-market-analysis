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
| AWS raw storage | CloudFormation stacks use `us-east-1`: `b3-market-storage` provides a private encrypted/versioned bucket and a $5 monthly budget, while `b3-market-alerts` provides pipeline failure notifications. The original ZIP is stored under its daily key. |
| Snowflake trial | The guarded X-Small warehouse and bronze tables exist. A dedicated ingestion service user authenticated with its restricted role on 2026-09-23. No bronze data load has been validated. |
| Pipeline and analytics | Astro CLI runs Airflow locally; Docker Compose runs Metabase and its Postgres metadata database. The raw, bronze, backfill, scheduling, and alert code is implemented with fixture checks. The bronze tables exist in the Snowflake trial. A complete local DAG run and S3/Snowflake replay have not yet been validated. dbt models, dashboards, and CI remain to be built. |

## Planned data flow

```mermaid
flowchart LR
    B3[B3 COTAHIST ZIP] --> S3[S3 raw archive]
    S3 --> B[Snowflake bronze: every source line]
    B --> S[dbt silver]
    S --> G[dbt gold]
    G --> M[Metabase dashboards]
    A[Airflow orchestration] -. schedules and checks .-> B3
    A -. loads .-> B
    A -. runs .-> G
```

The original B3 ZIP and S3 bucket have been checked. The full DAG path still
needs an end-to-end run and replay check.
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

The script executes [bootstrap.sql](infra/snowflake/bootstrap.sql) and
[bronze.sql](infra/snowflake/bronze.sql) as `ACCOUNTADMIN`. It creates the
guarded X-Small warehouse, bronze tables, and ingestion role. The warehouse
settings passed live checks on 2026-09-22, and bronze object creation passed
on 2026-09-23. A new account needs its own CLI connection; rerunning the
bootstrap does not extend an expired trial or restore its data.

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
metadata database. See [the Airflow guide](airflow/README.md) for the local
settings and DAG commands. There is no managed Astro deployment.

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

### Local Superset

[`superset/README.md`](superset/README.md) documents a separate local Apache
Superset environment for exploring Gold technical indicators in Snowflake.
It keeps Superset and Snowflake credentials in ignored local configuration.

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
