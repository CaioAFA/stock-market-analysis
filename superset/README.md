# Local Apache Superset

This environment runs Apache Superset, its Postgres metadata database, and
Redis locally. It is for personal analysis and development, not production.
Superset metadata lives in the `superset-postgres` Docker volume. Snowflake
credentials are entered in the Superset UI and are not stored in this project.

## Start Superset

From this directory:

```bash
cp .env.example .env
# Replace both placeholder values in .env with unique random values.
docker compose up --build -d
docker compose ps
```

Create the initial local administrator, choosing a strong local password when
prompted:

```bash
docker compose exec superset superset fab create-admin \
  --username admin \
  --firstname Local \
  --lastname Admin \
  --email you@example.com
```

Open <http://localhost:8088> and sign in with that account. Stop the local
environment with `docker compose down`; this preserves dashboard metadata.
`docker compose down --volumes` permanently deletes local Superset metadata.

## Create a read-only Snowflake user

Do not connect Superset as `ACCOUNTADMIN` or as the Airflow ingestion service.
Run the following as a Snowflake administrator, substituting a real password
only at execution time. Keep that password in a password manager.

```sql
USE ROLE ACCOUNTADMIN;

-- These examples target production. For staging, replace database B3_MARKET
-- with B3_MARKET_STAGING in the grants and connection URI.
CREATE ROLE IF NOT EXISTS B3_MARKET_SUPERSET_ROLE;
GRANT USAGE ON WAREHOUSE B3_MARKET_WH TO ROLE B3_MARKET_SUPERSET_ROLE;
GRANT USAGE ON DATABASE B3_MARKET TO ROLE B3_MARKET_SUPERSET_ROLE;
GRANT USAGE ON SCHEMA B3_MARKET.GOLD TO ROLE B3_MARKET_SUPERSET_ROLE;
GRANT SELECT ON ALL TABLES IN SCHEMA B3_MARKET.GOLD TO ROLE B3_MARKET_SUPERSET_ROLE;
GRANT SELECT ON FUTURE TABLES IN SCHEMA B3_MARKET.GOLD TO ROLE B3_MARKET_SUPERSET_ROLE;

CREATE USER B3_MARKET_SUPERSET_USER
  PASSWORD = '<generate-a-unique-password>'
  DEFAULT_ROLE = B3_MARKET_SUPERSET_ROLE
  DEFAULT_WAREHOUSE = B3_MARKET_WH
  MUST_CHANGE_PASSWORD = FALSE;
GRANT ROLE B3_MARKET_SUPERSET_ROLE TO USER B3_MARKET_SUPERSET_USER;
```

If the user already exists, create only the role and grants above, then grant
the role to that user. The role is deliberately limited to read access in Gold.

## Connect Snowflake in Superset

1. In Superset, open **Settings → Data: Database Connections → + Database**.
2. Select **Snowflake**. If it does not appear, rebuild the custom image with
   `docker compose build --no-cache` and restart the environment.
3. Name the connection `B3 Market` and enter this SQLAlchemy URI, replacing the
   placeholders. URL-encode a password that contains reserved URL characters.

   ```text
   snowflake://B3_MARKET_SUPERSET_USER:<url-encoded-password>@<organization-account-identifier>/B3_MARKET?role=B3_MARKET_SUPERSET_ROLE&warehouse=B3_MARKET_WH
   ```

4. Click **Test Connection**, then **Connect**.
5. Open **Datasets → + Dataset**, select database `B3 Market`, schema `GOLD`,
   and table `FCT_PRICE_TECHNICAL_INDICATOR`.

Use `trade_date` as the temporal column. Build a time-series line chart with
`high_price`, `low_price`, `close_price`, `ema_9_close`, `ema_21_close`,
`wma_50_close`, and `wma_200_close`, filtered by `ticker`. Keep null indicator
values as gaps.

## References

- [Superset Docker Compose](https://superset.apache.org/docs/installation/docker-compose/)
- [Superset Snowflake driver and URI](https://superset.apache.org/user-docs/databases/supported/snowflake/)
