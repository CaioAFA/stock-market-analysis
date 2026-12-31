#!/usr/bin/env bash
# Stop on errors, unset variables, and failures inside pipelines.
set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 || -z "$1" || ( $# -eq 2 && -z "$2" ) ]]; then
  printf 'Usage: %s <snowflake-connection-name> [sql-file]\n' "$0" >&2
  exit 2
fi

# Allow only the two database names before inserting one into the SQL templates.
database="${MARKET_APP_SNOWFLAKE_DATABASE-}"
case "$database" in
  B3_MARKET|B3_MARKET_STAGING) ;;
  *) printf 'MARKET_APP_SNOWFLAKE_DATABASE must be B3_MARKET or B3_MARKET_STAGING\n' >&2; exit 2 ;;
esac

if ! command -v snow >/dev/null 2>&1; then
  printf 'Snowflake CLI (snow) is not installed. See infra/snowflake/README.md.\n' >&2
  exit 127
fi

# An explicit path runs one file; otherwise, use all SQL files in the project.
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ $# -eq 2 ]]; then
  sql_files=("$2")
else
  # Use a predictable alphabetical order and detect an empty directory.
  export LC_ALL=C
  shopt -s nullglob
  sql_files=("${script_dir}"/../infra/snowflake/*.sql)
  if [[ ${#sql_files[@]} -eq 0 ]]; then
    printf 'No SQL files found in infra/snowflake\n' >&2
    exit 1
  fi
fi

# Render to a temporary file so the checked-in templates remain unchanged.
# The EXIT trap removes it on both success and failure.
temp_sql="$(mktemp "${TMPDIR:-/tmp}/b3-snowflake.XXXXXXXX.sql")"
trap 'rm -f -- "$temp_sql"' EXIT
for sql_file in "${sql_files[@]}"; do
  # Replace the target database and remove the first-line direct-execution guard.
  sed -e "s/{{MARKET_APP_SNOWFLAKE_DATABASE}}/${database}/g" \
      -e '1s/^{{SNOWFLAKE_SQL_RUNNER}}$//' "$sql_file" > "$temp_sql"
  printf 'Executing %s against database %s\n' "$sql_file" "$database" >&2
  # A CLI failure stops the loop; earlier statements may already have committed.
  snow sql --connection "$1" --filename "$temp_sql" --local-only --enable-templating NONE
done
