# B3 Stock-Market Analytics Portfolio Project

## Summary

Build an educational research platform for B3 market data. The initial analytics scope covers 20 curated tickers across five peer groups; planned swing-strategy research scans current tickers using a rolling three-year history. The platform collects end-of-day prices, models them in dbt's medallion layers, compares sector peers, and later measures price movement around sourced news. Strategy alerts describe simulated research opportunities, not investment recommendations.

## Progress Tracking Rules

- Treat every phase item as incomplete until its stated behavior has been validated.
- After validation succeeds, change its checklist marker from `- [ ]` to `- [x]` and add a brief note naming the check or evidence used.
- Do not mark work complete based only on implementation; record failed or blocked validation as incomplete with the reason.
- Review this checklist at the end of each working session so the plan remains the source of truth for project progress.

## Credential configuration

- Credentials should use shared configuration across projects. Telegram tasks retrieve their token and chat ID directly from OCI Vault at task execution; migrate other credentials deliberately, using environment variables where appropriate, including for dbt, Airflow, local databases, and external services. Use consistent variable names and a shared environment configuration so each credential can be configured once and made available to the components that need it.
- Keep actual credential values out of version control, documentation, and logs. Document variable names and non-secret examples in an environment template; distribute the values securely to each runtime.
- [ ] Inventory existing credential configuration and migrate each component to the shared environment-variable convention. Validate that each service receives the required values and that no credentials are exposed in tracked files or logs.

## Initial Universe

The initial scope is 20 B3 tickers across five peer groups. Ticker/provider compatibility remains a prerequisite to completing Phase 0.

Benchmark: `BOVA11`, using its B3 cash-market (`TPMERC=010`) quotation as the common comparison series. The peer-group table below is the project's manual sector mapping.

| Group | Tickers |
| --- | --- |
| Financials | `ITUB4`, `BBDC4`, `BBAS3`, `BPAC11` |
| Oil & Gas | `PETR4`, `PRIO3`, `BRAV3`, `VBBR3` |
| Utilities | `AXIA3`, `EQTL3`, `SBSP3`, `CPLE3` |
| Materials & Industrials | `VALE3`, `EMBJ3`, `WEGE3`, `CSNA3` |
| Consumer & Services | `ABEV3`, `RENT3`, `LREN3`, `MGLU3` |

### Daily Data Decision

- Target grain: one daily end-of-day OHLCV bar per ticker, with an initial rolling one-year backfill and one collection after each B3 trading day.
- Primary source: B3 COTAHIST compressed fixed-width historical quotation files. Validate before S3 upload, then preserve each original ZIP and its source metadata. Load every source line into Snowflake bronze; apply the selected spot-market universe only in later models.
- B3 states that COTAHIST prices are not adjusted for corporate actions. Returns, volatility, drawdown, and performance comparisons must not be published until affected dates are flagged or an adjusted-price model using dividends, splits, and other corporate actions has been validated.
- Treat full raw-data redistribution as a separate licensing/release decision. Publish ingestion code and small fixtures by default, not the complete downloaded dataset.

## Phase 0 — Scope, data contract, and cost guardrails

- [x] Select the 20-ticker universe, five peer groups, `BOVA11` benchmark, and manual mapping; document the project as research, not financial advice. Evidence: `scripts/validate_cotahist.py` validated the 2026-09-01 COTAHIST file and found exactly one cash-market record for every selected ticker and the benchmark; the mapping is recorded above and the research-only disclaimer is in the Summary.
- [x] Select and validate B3 COTAHIST as the primary source for a rolling year of daily OHLCV data for the selected tickers. Evidence: B3's historical-quotation documentation confirms the format, and `scripts/validate_cotahist.py` passed ZIP integrity, fixed-width structure, header/trailer, date, numeric-field, OHLC, record-count, and ticker-coverage checks against `COTAHIST_D01092026.ZIP` (17,785 detail records; 21 selected cash-market records). Its unadjusted-price limitation is recorded above. Retain raw files and source metadata so the adapter can be reproduced or swapped.
- [x] Provision S3 with encrypted, date-partitioned raw files and lifecycle rules; add AWS budget alerts. Do not commit credentials. Evidence: CloudFormation stack `b3-market-storage` reached `CREATE_COMPLETE` in `us-east-1`; live S3 checks confirmed AES256 default/object encryption, public-access blocks, versioning, and 7-day incomplete-upload/90-day noncurrent-version lifecycle settings. The original 2026-09-01 B3 ZIP passed `scripts/validate_cotahist.py` and was uploaded under the daily `trade_date=2026-09-01` key; S3 `head-object` returned the expected object size and single-part ETag. AWS Budgets reported the $5 monthly cost budget with 80% forecasted and 100% actual alerts.
- [x] Create a 30-day Snowflake trial environment with a smallest-size warehouse, auto-suspend of five minutes or less, resource monitor, and explicit teardown checklist. Evidence: `snow connection test -c b3-market-trial` passed, and `bash scripts/bootstrap_snowflake.sh b3-market-trial` completed on 2026-09-22. Live `SHOW WAREHOUSES` reported `B3_MARKET_WH` as suspended, Standard X-Small, with 60-second auto-suspend and `B3_MARKET_MONITOR` assigned. Live `SHOW RESOURCE MONITORS` reported a 5-credit monthly quota with notify at 50%, suspend at 80%, and immediate suspend at 90%. `infra/snowflake/README.md` documents connection setup, validation, and teardown. Snowflake trial credits expire after 30 days, so no permanent live dashboard is assumed.

## Phase 1 — Minimum end-to-end platform

- [x] Use Astro CLI for local Airflow development, with Metabase and its Postgres metadata database in Docker Compose; keep `.env.example`, health checks, and one local startup script. Evidence: Astro CLI 1.43.1 with Runtime `3.3-7` runs standalone; its 2026-09-23 restart installed `pytest==8.4.2`, `astro dev parse --standalone` passed, and `/api/v2/monitor/health` reported healthy metadata database, scheduler, triggerer, and DAG processor. `scripts/start_local.sh` completed on 2026-09-23 after handling already-running Airflow; `docker compose ps` reported healthy Metabase and Postgres containers, and Metabase `/api/health` returned `{"status":"ok"}`. `docker compose config -q` and `bash -n scripts/start_local.sh` passed. After project DAGs were added, Astro's parser and both generated DAG integrity checks passed.
- [x] Validate the implemented raw/bronze contract in `infra/snowflake/DATA_CONTRACT.md`: validated immutable S3 ZIPs and manifests → Snowflake bronze file metadata and every original TXT line. Evidence: user confirmed completion; detailed validation records are not recorded here.
- [x] Validate raw/bronze keys and checks: S3 bucket, key, optional version, and line number for source records; trade date and ticker for later daily bars; UTC fetch/load timestamps; pre-upload archive integrity; complete bronze line counts; and replay idempotency. Record market-data quality findings without filtering bronze. Evidence: user confirmed completion.
- [x] Validate the implemented Airflow workflows: an idempotent one-year historical backfill, daily end-of-day collection after B3 data publication, pre-upload validation, reconciliation, S3 upload, Snowflake bronze load, and failure alerting. Evidence: user confirmed completion.
- [x] Validate the local Airflow pipeline with a complete daily run, bounded one-year backfill, safe reruns, alerts, and a runbook for when the local scheduler or credentials are unavailable. Managed Astro deployment is out of scope. Evidence: user confirmed completion.

### Session checkpoint — 2026-09-22 to 2026-09-23

- The Astro project lives in `airflow/`; the generated example DAG and example test were removed. The root `compose.yaml` now serves only Metabase and Postgres. The generated root `.env` from the earlier Compose setup contains unused Airflow keys; keep it private, and do not assume it matches a future production deployment.
- A fresh shell resolved persistent `uv` at `/home/caio-personal/.local/bin/uv`, and `uv --version` reported `0.12.18` on 2026-09-23. The earlier `astro dev parse --standalone` failure was caused by missing `pytest`; adding `pytest==8.4.2` to `airflow/requirements.txt` and restarting Astro resolved it.
- Early status check on 2026-09-23: Astro CLI 1.43.1 was available, Airflow standalone was stopped, and Docker Engine was unavailable. Docker Engine later became reachable and the local services were validated as recorded above.
- Astro standalone restarted on 2026-09-23 with `pytest==8.4.2` installed. `astro dev parse --standalone` passed. The generated DAG integrity test was skipped because there are no project DAGs yet, so this verifies the parser and dependency installation rather than any project DAG. `/api/v2/monitor/health` reported healthy metadata database, scheduler, triggerer, and DAG processor. The local startup script then completed twice with Astro already running; its second run also confirmed that the healthy Compose services are reusable.
- The root `README.md` was updated on 2026-09-23 to describe Airflow as a local Astro standalone process and Metabase/Postgres as the only Compose containers. The user later decided not to deploy to managed Astro.

### Session checkpoint — raw/bronze contract and DAG structure (2026-09-23)

- Agreed to limit the current implementation to S3 raw and Snowflake bronze. `infra/snowflake/DATA_CONTRACT.md` records the immutable S3 key/version reference, source manifest, bronze file/line grains, date and UTC timestamp meanings, and validation boundary. The later logical daily bar key is (`ticker`, `trade_date`, `bar_interval='1d'`); bronze source-line identity is (`s3_bucket`, `s3_key`, `s3_version_id`, `line_number`). No intraday bar timestamp is invented.
- Agreed to validate the complete ZIP before S3 upload and load **every** TXT line into bronze, including header, all detail records, and trailer. Bronze preserves source text and provenance with no ticker or market filter, price conversion, or logical-bar deduplication. Market-data anomalies and selected-ticker gaps are reconciliation findings, not bronze row filters. The current CLI validator still filters selected cash-market rows and rejects normal annual archives, so it does not yet implement this contract.
- Created the `b3_cotahist_daily` workflow in `airflow/dags/b3_cotahist.py` with request preparation, download, pre-upload validation, S3 raw upload, Snowflake bronze load, and reconciliation tasks. Historical processing now uses Airflow's native `backfill create` command against this scheduled DAG; it skips B3 holidays. This supersedes the earlier dedicated mapped backfill DAG.
- Validation evidence: `astro dev parse --standalone` passed with two generated DAG integrity checks; a DagBag inspection found both DAGs with the expected task order and no import errors. This validates DAG structure only. The raw/bronze contract and Phase 1 pipeline checklist items remain incomplete until data operations and replay checks pass.

### Completed pipeline validation

1. [x] Complete an end-to-end daily run against S3 and Snowflake.
2. [x] Validate a bounded backfill, identical replay, full bronze line counts/text, market-data findings, and malformed-source rejection.
3. [x] Run the local scheduler through a publication window and document recovery after missed runs or expired credentials. Managed Astro is out of scope.

Evidence for these items: user confirmed completion; detailed run evidence is not recorded here.

### Session checkpoint — download, validation, and raw upload code (2026-09-23)

- Added `airflow/include/cotahist_raw.py` with bounded HTTPS download to local staging and streaming pre-upload validation of daily and annual files. It checks member naming, ZIP CRC through full reads, 245-byte records, header/trailer, dates, numeric encodings, and detail count. It accepts duplicate or missing selected tickers so bronze can preserve all source lines. It returns hashes and counts as small metadata.
- Added `airflow/include/cotahist_s3.py` with the contract's S3 keys, conditional immutable object creation, a JSON manifest, replay handling based on S3 object identity, and changed-content conflict handling. `B3_RAW_BUCKET` is required at runtime. The daily DAG calls these functions; backfill selection and bronze/reconciliation still fail explicitly.
- `PYTHONPATH=airflow airflow/.venv/bin/python -m pytest -q airflow/tests/test_cotahist_raw.py airflow/tests/test_cotahist_s3.py` passed (9 tests), and `astro dev parse --standalone` passed (2 DAG integrity checks). The new validator also passed on the original `data/cotahist/COTAHIST_D01092026.ZIP`: 17,785 detail records, 17,787 total lines, 21 selected cash records, and no reported OHLC or quotation-factor anomalies. Live download and S3 behavior remain unvalidated. The phase checkboxes stay open.

### Session checkpoint — local-only Phase 1 rewrite (2026-09-23)

- Reworked source naming, download, validation, S3 storage, and local settings according to `.agents/skills/project-coding-style/SKILL.md`. DAG tasks now call reusable helpers, and ZIP bytes stay task-local. Daily collection has a 20:00 São Paulo schedule with a rescheduling publication sensor; historical processing uses Airflow's native `backfill create` command for checked 2025–2026 B3 sessions. The user explicitly removed managed Astro deployment from scope.
- Added `infra/snowflake/bronze.sql` and a source-preserving loader that stages numbered JSON lines, merges file/line rows transactionally, and reconciles counts and sampled text. The SQL ran successfully in the Snowflake trial on 2026-09-23, creating two empty bronze tables and the ingestion role. This validates DDL only, not an end-to-end load.
- Added an SNS alert topic, a DAG failure callback, local environment examples, and setup documentation. The topic is managed by the dedicated `b3-market-alerts` CloudFormation stack in `us-east-1`.
- Generated an encrypted local Snowflake ingestion key in gitignored `airflow/auth/`, configured the ignored local Airflow connection, and created `B3_MARKET_INGEST_SVC` with `B3_MARKET_INGEST_ROLE` in the trial account. A direct read-only Python connector query returned `('B3_MARKET_INGEST_SVC', 'B3_MARKET_INGEST_ROLE')` on 2026-09-23. A successful Airflow load is still required.
- `PYTHONPATH=airflow airflow/.venv/bin/python -m pytest -q airflow/tests` passed 15 tests, and `astro dev parse --standalone` passed two DAG integrity checks. The original 2026-09-01 ZIP still validated with 17,787 total lines. The user declined a further live S3 writer check, so live raw upload, bronze loading/replay, and scheduled collection remain unvalidated. Leave their Phase 1 checkboxes incomplete.

### Session checkpoint — COTAHIST contract and SNS verification (2026-10-11)

- Removed SHA-256 storage, metadata, and reconciliation from the raw-to-bronze pipeline. The bronze file/source-line identity is now the S3 bucket, key, optional version ID, and line number. The loader retains every TXT line, while reconciliation compares every ordered source line to bronze.
- Removed the dedicated backfill DAG. Historical ranges use Airflow's native `backfill create` command against `b3_cotahist_daily`.
- Created and confirmed the SNS alert subscription in `us-east-1`. The local `sns_subscription_test` DAG intentionally failed, invoked `notify_dag_failure`, and delivered the alert after the AWS IAM Identity Center session was renewed. The earlier failed publish was caused by an expired AWS SSO refresh token, not by the callback.
- Standardized project CloudFormation, Airflow alert configuration, and documentation on `us-east-1`. No project source or documentation reference remains for the former region.
- The remaining Phase 1 work is live raw/bronze validation and local scheduler recovery validation; it is intentionally deferred to the next session.

## Phase 2 — dbt analytics and first dashboards

- [x] Review the completed COTAHIST silver-model split: confirm `fct_cotahist_daily_bar`, `dim_asset`, the manual peer-group seed, dbt tests, and removal of `SILVER_COTAHIST_DAILY_BAR` meet the intended design. Evidence: user confirmed completion.
- [ ] Build `dim_sector`, trading-calendar models, and gold marts for returns, rolling volatility, drawdown, volume variation, benchmark-relative performance, and same-sector comparisons.
- [ ] Publish dbt documentation with source lineage, model descriptions, freshness expectations, tests, and an architecture diagram.
- [ ] Build Metabase dashboards: market overview, ticker detail, sector comparison, price/volume trends, return ranking, volatility/drawdown, and pipeline-data freshness. Persist Metabase's own metadata in Postgres, not its disposable embedded database.

### Session checkpoint — COTAHIST silver model split

- Replaced the mixed silver model design with `fct_cotahist_daily_bar` at retained source-line grain and `dim_asset` at latest ticker state. The fact retains market-day and provenance attributes; the dimension owns issuer/security attributes and joins the project-owned manual peer-group seed for the 20 curated equities plus `BOVA11` as `Benchmark ETF`.
- A full-refresh and a repeated incremental `dbt build --select cotahist_asset_peer_group fct_cotahist_daily_bar+` each passed all 29 nodes: source-line reconciliation, fact-to-dimension coverage, and exact seed mappings. Phase 2 remains incomplete because its canonical price fact, calendar, sectors, gold marts, documentation, and dashboards are not yet built.

## Phase 3 — Engineering credibility and Slim CI

- [ ] Add GitHub Actions for formatting/linting, unit tests, `dbt parse`, and a Slim CI job using stored production dbt artifacts, `state:modified+`, and `--defer`; deploy workflow regenerates and publishes the manifest only after successful main-branch runs.
- [ ] Add tests for source parsing, pagination/rate-limit retries, S3 partitioning, replay/idempotency, dbt uniqueness/not-null/accepted-range/relationships tests, and a controlled end-to-end fixture run.
- [ ] Add observable run metadata: Airflow run IDs, row counts, source response status, dbt invocation artifacts, freshness checks, warehouse-cost monitoring, and a runbook for late data or failed reruns.

## Planned work — Daily swing-strategy research and alerts

- [ ] Extract the notebook's reusable backtest, six strategies, 21 reward/risk settings, ranking, and interactive reporting into testable Airflow application modules. Read the Snowflake gold indicator model instead of a local export; retain the notebook's account and risk assumptions and research reports. Ensure three years of historical data are available.
- [ ] After successful trading-day ingestion and reconciliation, run the dbt build and tests, verify the expected trading date is present, and backtest each ticker with a current bar over the preceding three years. Skip market closures, prevent overlapping runs, and make date-scoped writes safe to rerun. Record failures, stale data, and run metadata.
- [ ] Rank strategy and parameter combinations per ticker by realized trading profit plus compounded returns on idle cash, using a configurable fixed annual rate initially set to 10% and deterministic tie-breakers. Persist full results, winning parameters, data date, and assumptions in Snowflake. Validate corporate-action treatment before publishing performance comparisons, as required by the daily data decision above.
- [ ] Use Itaú Corretora as the source for fractional-market current prices. A session-aware DAG is configured for 20 minutes after open and close in São Paulo time, with the 2027 U.S.-daylight-saving close provisional until confirmed by B3; deployment and validation remain. Verify access terms, fractional-ticker coverage, freshness and delay against broker data before relying on it. It currently retrieves all current strategy tickers, not open-position state. Two snapshots cannot identify the exact time a stop or target was hit or guarantee that a brief touch is observed. This price-only collection does not capture the opening price needed to reproduce the next-open entry check.
- [ ] Send next-session entry candidates to Telegram after the signal session closes, with ticker, signal date, strategy, signal close, initial stop, risk and target parameters, and a chart of the last 30 bars showing relevant indicators and levels. Explain that the candidate is valid for the next trading session's open and that the backtest skips an open at or below the stop. Label entry-dependent levels as estimates until an entry price is known. Include a ChatGPT deep link containing trade details and a prompt requesting an assessment of current market conditions; the chart must be attached separately to ChatGPT by the recipient.
- [ ] On the next trading day, send Telegram updates using the collected price, its timestamp, initial or active stop, target, and relevant entry or position status. Calculate risk and target from the recorded entry price and saved strategy parameters; clearly distinguish an eligible candidate, a simulated entry, and a confirmed actual fill. Decide how actual fills are supplied before treating a position as real. Continue reporting open positions on subsequent trading days until an exit, with close-based exit rules and the holding limit evaluated separately.
- [ ] Evaluate entry and exit signals for simulated positions using the next-session opening price rather than opening a position on the signal alone. Retain the entry strategy and parameters until exit even if the daily winner changes. Persist signal, quote, position, and delivery state to limit duplicates on retries; flag uncertain Telegram deliveries for review. Reconcile entry-day stop and target handling with the backtest, which currently starts checking these on the session after entry.
- [ ] Validate the extracted results against the notebook and test cash compounding, ties, open positions, final-bar signals, market closures, stale data, twice-daily quote collection, opening eligibility, actual versus simulated fills, reruns, strategy changes, exit detection, charts, and Telegram failure and uncertain-delivery handling. Check the Airflow 3 task graph and perform a non-production end-to-end run before enabling the schedule.

## Phase 4 — News and pattern research

- [ ] Add news only after choosing sources whose API terms permit the intended storage/display. Store article URL, publisher, publication time, ticker/sector association, extraction time, and provenance; do not scrape or redistribute unlicensed content.
- [ ] Start with transparent event studies: returns in defined windows before/after news, comparison with sector/benchmark, article volume, and manually validated sentiment labels. Add automated sentiment or clustering only after a labeled evaluation set and clear accuracy/error reporting.
- [ ] Present findings as hypotheses and historical associations, including limitations such as survivorship bias, corporate actions, delayed data, missing news, and correlation not implying causation. Spark stays out of the MVP; add a Spark container only if data volume or feature workloads exceed SQL/dbt practicality.

## Phase 5 — Portfolio release

- [ ] Produce a public GitHub repository with a polished README, architecture diagram, setup guide, cost controls, data-source/licensing notes, dashboard screenshots, dbt docs export, sample anonymized/fixture data, and a short recorded walkthrough. A root `README.md` now summarizes current evidence, planned architecture, run commands, data limits, and cost controls; the remaining release artifacts and public repository validation are pending.
- [ ] Write a LinkedIn case-study post covering the business question, architecture choices, medallion lineage, data-quality controls, Slim CI, insights discovered, and next iteration.
- [ ] Defer the personal-website integration decision until you choose between a static case study/video and funding a hosted live dashboard.

## Test Plan

- Backfill and daily rerun produce no duplicate price bars and preserve raw source files.
- dbt tests catch invalid OHLCV, missing keys, broken sector mappings, and stale sources.
- CI runs only modified dbt models plus affected descendants while deferring unchanged upstream relations.
- Dashboard totals match gold-mart queries for selected ticker/date/sector fixtures.
- News-event calculations are reproducible from stored provenance and do not imply trade advice.
- Swing backtests and alerts satisfy the validation scenarios in the planned work above; results and signals remain reproducible and rerun-safe.

## Assumptions

- Initial market: Brazilian equities; initial scope: 12–20 tickers.
- Airflow: Docker Compose locally using Airflow 3. Scheduled collection and future strategy workflows run only while the local services and credentials are available; no managed Astro deployment.
- Dashboard: self-hosted Metabase in Docker.
- Snowflake: trial only, no post-trial paid runtime.
- Website delivery: intentionally deferred.

## References

- [Astro CLI standalone mode](https://www.astronomer.io/docs/astro/cli/release-notes/)
- [Snowflake trial documentation](https://docs.snowflake.com/en/user-guide/admin-trial-account)
- [AWS S3 FAQ](https://aws.amazon.com/s3/faqs/)
- [Metabase Docker guidance](https://www.metabase.com/docs/latest/installation-and-operation/running-metabase-on-docker)
- [dbt defer reference](https://docs.getdbt.tech/reference/node-selection/defer/)
- [B3 public data hub](https://www.b3.com.br/en_us/data/hub-de-dados-publicos/)
- [B3 market-data policy](https://www.b3.com.br/data/files/66/61/27/F2/DCCFF91094DCD8F9AC094EA8/Market%20Data%20B3%20Consumption%20Policy%20V1.1.pdf)
- [brapi pricing and coverage](https://brapi.dev/pricing)
- [brapi API limits](https://web-next.brapi.dev/faq/quais-as-limitacoes)
