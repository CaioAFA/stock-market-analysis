# Snowflake Trial Setup

This guide rebuilds the Snowflake part of the B3 market project after a trial
account expires. The S3 raw archives remain available; the replacement
Snowflake account starts empty, so its warehouse, bronze tables, role, and
Airflow service user must be created again.

Do not put passwords, private keys, account credentials, or the contents of
`airflow/.env` in Git.

## Before starting

- Use the replacement Snowflake trial account, preferably on AWS in
  `us-east-1` and Standard edition, to match the project's S3 bucket.
- Sign in to Snowsight and use a user with the `ACCOUNTADMIN` role.
- Keep the new account's organization-account identifier handy. It looks like
  `<organization>-<account>`, for example `ABC123-XY45678`.
- Do not add a payment method for this trial-only project.

## 1. Configure and test the administrator CLI connection

Create or update a local Snowflake CLI connection for the new account. Use the
new account identifier, your administrator username and password, and the
`ACCOUNTADMIN` role. Do not use `externalbrowser` unless this specific account
has an SAML single-sign-on provider configured.

The earlier error below was caused by a connection configured with
`authenticator = externalbrowser` when the trial did not have a usable SAML
identity provider:

```text
390190: error related to the SAML Identity Provider account parameter
```

For an ordinary trial login, remove that authenticator setting or recreate the
connection with Snowflake's normal username/password authentication. Then test
the connection:

```bash
snow connection test -c b3-market-trial
```

Only continue after this succeeds.

## 2. Bootstrap the project objects

From the repository root, run:

```bash
MARKET_APP_SNOWFLAKE_DATABASE=B3_MARKET bash scripts/bootstrap_snowflake.sh b3-market-trial
```

The script runs `infra/snowflake/bootstrap.sql` and
`infra/snowflake/bronze.sql`. It creates:

- `B3_MARKET_WH`: Standard X-Small warehouse, initially suspended, with a
  60-second auto-suspend.
- `B3_MARKET_MONITOR`: 5-credit monthly monitor; notify at 50%, suspend at
  80%, and suspend immediately at 90%.
- `B3_MARKET.BRONZE` and its COTAHIST file and source-line tables.
- `B3_MARKET_INGEST_ROLE`: the restricted Airflow ingestion role.

Review the script output. Confirm the warehouse is suspended, X-Small, has a
60-second auto-suspend, and is assigned to `B3_MARKET_MONITOR`. Enable
Snowflake email notifications so monitor notices reach you.

## 3. Create the Airflow service key

Airflow must use a non-human service user rather than the `ACCOUNTADMIN`
connection. Create an encrypted RSA private key locally:

```bash
mkdir -p airflow/auth
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 \
  -aes-256-cbc -out airflow/auth/snowflake_ingest_key.p8
chmod 600 airflow/auth/snowflake_ingest_key.p8
```

Choose and securely retain the passphrase. The private key and passphrase must
not be committed or shared. Print the corresponding public key as one base64
line:

```bash
openssl pkey -in airflow/auth/snowflake_ingest_key.p8 -pubout -outform DER \
  | openssl base64 -A
```

Copy the command output. It is the public key; do not copy a PEM header or
footer.

## 4. Create and authorize the service user

In a Snowsight worksheet, as `ACCOUNTADMIN`, run the following. Replace the
placeholder with the public-key output from the previous step.

```sql
USE ROLE ACCOUNTADMIN;

CREATE USER IF NOT EXISTS B3_MARKET_INGEST_SVC
  TYPE = SERVICE
  DEFAULT_ROLE = B3_MARKET_INGEST_ROLE
  DEFAULT_WAREHOUSE = B3_MARKET_WH;

ALTER USER B3_MARKET_INGEST_SVC
  SET RSA_PUBLIC_KEY = '<public-key-base64>';

GRANT ROLE B3_MARKET_INGEST_ROLE TO USER B3_MARKET_INGEST_SVC;
```

Verify that a key fingerprint is present:

```sql
DESCRIBE USER B3_MARKET_INGEST_SVC;
```

This service user authenticates with its private key. Do not set a password or
use `externalbrowser` for it.

## 5. Configure Airflow locally

In the ignored `airflow/.env`, create or update this connection. Replace the
account identifier and passphrase; use the absolute path to the private key.

```text
AIRFLOW_CONN_SNOWFLAKE='{"conn_type":"generic","login":"B3_MARKET_INGEST_SVC","password":"<ssh-key-passphrase>","extra":{"account":"<organization-account>","private_key_file":"/apps/market/airflow/auth/snowflake_ingest_key.p8"}}'
```

Use `AIRFLOW_CONN_SNOWFLAKE`: the project code requests the connection ID
`Snowflake`. The older `AIRFLOW_CONN_B3_MARKET_SNOWFLAKE` example in
`infra/snowflake/README.md` does not match that runtime connection ID.

If the key passphrase contains a single quote, double quote, or backslash, it
must be escaped for both the shell and JSON. To avoid accidental formatting
errors, use a strong passphrase consisting of letters, digits, and safe symbols
such as `.`, `_`, `-`, `!`, `@`, `%`, `+`, and `=`.

Protect and reload the local configuration:

```bash
chmod 600 airflow/.env
cd airflow
astro dev stop --standalone
astro dev start --standalone
```

## 6. Run and validate the pipeline

Manually trigger `b3_cotahist_daily` for an available archive date. The
successful early task logs should show that Airflow:

1. reads the raw S3 manifest;
2. downloads and validates the COTAHIST ZIP;
3. prepares numbered source lines; and
4. connects using the `Snowflake` Airflow connection.

Then let the bronze-load task finish and run the reconciliation task. This is
the pending Phase 1 validation: it proves the complete raw S3 archive can be
loaded into the empty replacement account and checked line-for-line.

## Troubleshooting the authentication sequence

| Error | Meaning | Fix |
| --- | --- | --- |
| `390190` SAML Identity Provider account parameter | The human CLI connection was configured for browser SSO, but the trial has no usable SAML IdP configuration. | Remove `externalbrowser`; use normal Snowflake username/password authentication for the administrator connection. |
| `Incorrect password, could not decrypt key` | Airflow found the private key file, but its connection passphrase cannot decrypt it. | Check the key locally with `openssl pkey -in airflow/auth/snowflake_ingest_key.p8 -noout`, then correct the `password` in `AIRFLOW_CONN_SNOWFLAKE` and restart Astro. |
| `390144` JWT token is invalid | Airflow decrypted the key and reached Snowflake, but the public key registered for `B3_MARKET_INGEST_SVC` does not match the local private key. | Derive the public key again from the exact private-key path Airflow uses and rerun `ALTER USER ... SET RSA_PUBLIC_KEY = '<public-key-base64>'`. Then retry the bronze task. |

After a failed bronze task, retry that task after correcting authentication. The raw S3 archive is immutable, and the bronze loader is designed for safe replay.

## Trial-cost guardrails

Keep workloads limited to the project warehouse, watch the trial balance in
Snowsight, and leave `B3_MARKET_WH` suspended whenever it is not actively
running. The resource monitor protects this user-managed warehouse, but does
not cover storage or serverless features.

When the trial ends, retain the S3 raw data and project evidence; do not rely
on the temporary Snowflake account as permanent storage.
