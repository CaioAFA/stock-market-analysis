# Snowflake trial bootstrap

The trial starts when the account is created and lasts 30 days or until its
free usage balance runs out. Sign up only when ready to run the warehouse work.
Record the trial's start and end dates privately. Do not add a payment method
or upgrade the account for this portfolio project.

## Setup

1. Open the [official trial signup](https://signup.snowflake.com/) and create
   the account with your own email. Choose **AWS**, **South America (São Paulo,
   `sa-east-1`)**, and **Standard** edition if those options are offered. The
   S3 raw bucket is already in `sa-east-1`; matching cloud and region avoids
   cross-region transfer for the planned load. Confirm the activation email,
   sign in to Snowsight, and record the actual Snowflake region and trial dates.
2. [Install Snowflake CLI](https://docs.snowflake.com/en/developer-guide/snowflake-cli/installation/installation)
   and [configure a named connection](https://docs.snowflake.com/en/developer-guide/snowflake-cli/connecting/configure-connections)
   for this account. Keep credentials in Snowflake CLI's user configuration or
   environment, outside this repository. Use an account administrator user.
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

   The runner executes [`bootstrap.sql`](bootstrap.sql) as `ACCOUNTADMIN`.
   This creates `B3_MARKET_WH` as an X-Small standard warehouse, initially
   suspended, with a 60-second auto-suspend and a 5-credit monthly resource
   monitor. The monitor notifies at 50%, suspends at 80%, and immediately
   suspends at 90% of quota.
4. Inspect the `SHOW WAREHOUSES` and `SHOW RESOURCE MONITORS` results from the
   script. On a new account, confirm the warehouse is suspended, its size is
   `X-Small`, its auto-suspend is 60 seconds, and `B3_MARKET_MONITOR` is
   assigned. Confirm the monitor quota, frequency, and triggers. Enable email
   notifications in Snowsight preferences and verify the account email.
5. Check the trial balance in Snowsight before and after running workloads.
   Resource monitors cover user-managed warehouses, not serverless features or
   storage. Keep these outside the MVP unless their cost is separately tracked.

For a replacement account, if Snowflake permits another trial, create a new
named Snowflake CLI connection and run the same command with that connection
name. Running the script does not extend an expired trial. The SQL reapplies
the warehouse settings and the monitor's quota and triggers on reruns. It
preserves the monitor's original monthly start date. Verify the frequency in
the `SHOW RESOURCE MONITORS` output; an unrelated pre-existing monitor with
the same name may have different settings. It does not move data or dbt
objects from an expired account; those need
their own recreation or reload steps in later phases.

## Teardown

Before the trial ends, record dbt artifacts, documentation, and dashboard
screenshots needed for the portfolio. Then run as `ACCOUNTADMIN`:

```sql
DROP WAREHOUSE IF EXISTS B3_MARKET_WH;
DROP RESOURCE MONITOR IF EXISTS B3_MARKET_MONITOR;
```

Review other project objects created in later phases and remove them when no
longer needed. Confirm the warehouse no longer appears in `SHOW WAREHOUSES`.
The portfolio must not rely on a live trial account after its expiration.

## References

- [Snowflake trial accounts](https://docs.snowflake.com/en/user-guide/admin-trial-account)
- [CREATE WAREHOUSE](https://docs.snowflake.com/en/sql-reference/sql/create-warehouse)
- [CREATE RESOURCE MONITOR](https://docs.snowflake.com/en/sql-reference/sql/create-resource-monitor)
- [Resource monitor limits](https://docs.snowflake.com/en/user-guide/resource-monitors)
