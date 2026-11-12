-- Run on each new trial account as ACCOUNTADMIN. Safe to rerun on an account.
-- The monitor applies to this project's warehouse only. It does not cover
-- serverless features or storage, so avoid enabling those for this trial.
USE ROLE ACCOUNTADMIN;

CREATE RESOURCE MONITOR IF NOT EXISTS B3_MARKET_MONITOR
  WITH CREDIT_QUOTA = 300
       FREQUENCY = MONTHLY
       START_TIMESTAMP = IMMEDIATELY
  TRIGGERS ON 50 PERCENT DO NOTIFY
           ON 80 PERCENT DO SUSPEND
           ON 90 PERCENT DO SUSPEND_IMMEDIATE;

-- IF NOT EXISTS leaves an existing monitor unchanged. Reapply the quota and
-- triggers without changing its monitoring period or resetting its start date.
-- The CREATE above sets MONTHLY for a new monitor; verify that on reruns.
ALTER RESOURCE MONITOR B3_MARKET_MONITOR
  SET CREDIT_QUOTA = 300
  TRIGGERS ON 50 PERCENT DO NOTIFY
           ON 80 PERCENT DO SUSPEND
           ON 90 PERCENT DO SUSPEND_IMMEDIATE;

CREATE WAREHOUSE IF NOT EXISTS B3_MARKET_WH
  WAREHOUSE_TYPE = STANDARD
  WAREHOUSE_SIZE = XSMALL
  AUTO_SUSPEND = 60
  AUTO_RESUME = TRUE
  INITIALLY_SUSPENDED = TRUE
  RESOURCE_MONITOR = B3_MARKET_MONITOR;

-- Reapply guardrails if the warehouse already existed.
ALTER WAREHOUSE B3_MARKET_WH SET
  WAREHOUSE_SIZE = XSMALL
  AUTO_SUSPEND = 60
  AUTO_RESUME = TRUE
  RESOURCE_MONITOR = B3_MARKET_MONITOR;

SHOW WAREHOUSES LIKE 'B3_MARKET_WH';
SHOW RESOURCE MONITORS LIKE 'B3_MARKET_MONITOR';
