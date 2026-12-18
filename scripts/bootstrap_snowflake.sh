#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 || -z "$1" ]]; then
  printf 'Usage: %s <snowflake-connection-name>\n' "$0" >&2
  exit 2
fi

if ! command -v snow >/dev/null 2>&1; then
  printf 'Snowflake CLI (snow) is not installed. See infra/snowflake/README.md.\n' >&2
  exit 127
fi

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
sql_file="${script_dir}/../infra/snowflake/bootstrap.sql"
bronze_sql_file="${script_dir}/../infra/snowflake/bronze.sql"
swing_strategy_sql_file="${script_dir}/../infra/snowflake/swing_strategy.sql"
swing_trade_signal_sql_file="${script_dir}/../infra/snowflake/swing_trade_signal.sql"

snow sql \
  --connection "$1" \
  --filename "$sql_file" \
  --local-only \
  --enable-templating NONE

snow sql \
  --connection "$1" \
  --filename "$bronze_sql_file" \
  --local-only \
  --enable-templating NONE

snow sql \
  --connection "$1" \
  --filename "$swing_strategy_sql_file" \
  --local-only \
  --enable-templating NONE

snow sql \
  --connection "$1" \
  --filename "$swing_trade_signal_sql_file" \
  --local-only \
  --enable-templating NONE
