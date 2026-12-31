# Local Snowflake setup from OCI Vault

This utility retrieves an Airflow Snowflake connection, its encrypted private
key, and a separate administrator connection from OCI Vault, then prepares
local Airflow, dbt, and Snowflake CLI configuration. Run it again after
rotating any secret.

## Prerequisites

- [UV](https://docs.astral.sh/uv/getting-started/installation/) and Python 3.10
  or newer. UV can install a compatible Python when needed.
- A configured OCI profile with permission to read the three secrets in the chosen
  vault and region: `SNOWFLAKE_CONFIG_JSON`, `SNOWFLAKE_PRIVATE_KEY`, and
  `SNOWFLAKE_CONFIG_JSON_ACCOUNTADMIN`.
- The JSON secret must contain `login`, the private-key passphrase in
  `password`, and `account` in `extra` (an object or JSON string). The key
  secret must contain a complete encrypted PKCS#8 RSA PEM. The administrator
  JSON must contain nonempty `account`, `user`, `password`, `role`, and `host`
  strings.
- Access to the Python package index for the initial dependency installation.

## Run

From the repository root:

```bash
cd scripts/local_setup
uv sync
export MARKET_APP_SNOWFLAKE_DATABASE=B3_MARKET_STAGING
uv run python setup_local.py \
  --oci-profile YOUR_PROFILE --vault-ocid YOUR_VAULT_OCID
```

`uv sync` creates the ignored `.venv` in this directory and installs the
dependencies declared in `pyproject.toml`. The script resolves repository
paths from its own location. For options and defaults, run:

```bash
uv run python setup_local.py --help
```

Use `--config-secret`, `--key-secret`, and `--admin-config-secret` to override
the secret names,
`--connection` to choose the dbt target and CLI connection name, and
`--schema`, `--warehouse`, and `--role` for local settings.
`MARKET_APP_SNOWFLAKE_DATABASE` is a required OS environment variable: use
`B3_MARKET_STAGING` for staging or `B3_MARKET` for production. The script
rejects missing or invalid values before retrieving secrets or writing files. Output
paths are also configurable; the key must be directly inside `airflow/auth`
to match the Compose mount. Output paths inside the repository must already be
Git-ignored.

## Files and verification

The script validates the encrypted key and passphrase before writing:

- `airflow/auth/snowflake_vault_key.p8`, mounted as
  `/opt/airflow/auth/snowflake_vault_key.p8` in Airflow.
- The `AIRFLOW_CONN_SNOWFLAKE` and `MARKET_APP_SNOWFLAKE_DATABASE` entries in
  `airflow/.env`; unrelated entries are preserved.
- The selected output and active target under `b3_market` in
  `~/.dbt/profiles.yml`; other outputs remain unchanged.
- The selected connection and `b3_market_admin` in Snowflake CLI's `config.toml`, or its sibling `connections.toml` when present. The default
  connection is unchanged. `b3_market_admin` is reserved for the administrator
  secret and is replaced on reruns.

Managed entries carry comments; PEM cannot contain one, so its path is printed
instead. Files are replaced individually with mode `0600`. The Airflow env and
dbt profile and Snowflake CLI connection file contain credentials, including
the administrator password in the CLI file: keep them private. Ensure `AIRFLOW_UID`
matches the host key owner so the container can read the key. If interrupted,
rerun the script; the files are not updated as a single transaction. Recreate
Airflow services after updating the env file.

Add `--check-dbt` and/or `--check-snow` to the run command for optional
connection checks for the selected ingestion connection, not the admin
connection. They require the corresponding CLI on `PATH`, network
access, and a provisioned Snowflake user. The script suppresses their output
to avoid exposing credentials. Snowflake CLI 3.17.1 or later can read the
passphrase stored in its connection file. If `PRIVATE_KEY_PASSPHRASE` is set,
it takes precedence; the optional CLI check clears it to verify the saved
passphrase. With a custom `--snow-config`, set `SNOWFLAKE_HOME` to its
directory when using the CLI.

See the [Airflow setup guide](../../airflow/README.md#local-snowflake-setup-from-oci-vault)
for the managed settings and Airflow context.
