#!/usr/bin/env python3
"""Configure local Snowflake clients from OCI Vault secrets."""

import argparse
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import yaml
import tomlkit
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

ROOT = Path(__file__).resolve().parents[2]
MARKER = "Managed by scripts/local_setup/setup_local.py"
OLD_MARKERS = ("Managed by scripts/snowflake_vault/setup_local.py",
               "Managed by scripts/setup_snowflake_vault.py",
               "Managed by scripts/snowflake_vault/setup_snowflake_vault.py")


def default_snow_config() -> Path:
    home = os.environ.get("SNOWFLAKE_HOME")
    if home and Path(home).expanduser().is_dir():
        return Path(home).expanduser() / "config.toml"
    legacy = Path("~/.snowflake").expanduser()
    if not home and legacy.is_dir():
        return legacy / "config.toml"
    return Path(os.environ.get("XDG_CONFIG_HOME", "~/.config")).expanduser() / "snowflake/config.toml"


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--oci-profile", required=True)
    parser.add_argument("--vault-ocid", required=True)
    parser.add_argument("--oci-config", default="~/.oci/config")
    parser.add_argument("--config-secret", default="SNOWFLAKE_CONFIG_JSON")
    parser.add_argument("--admin-config-secret", default="SNOWFLAKE_CONFIG_JSON_ACCOUNTADMIN")
    parser.add_argument("--key-secret", default="SNOWFLAKE_PRIVATE_KEY")
    parser.add_argument("--connection", default="b3_market")
    parser.add_argument("--airflow-env", type=Path, default=ROOT / "airflow/.env")
    parser.add_argument("--key-path", type=Path, default=ROOT / "airflow/auth/snowflake_vault_key.p8")
    parser.add_argument("--dbt-profile", type=Path, default=Path("~/.dbt/profiles.yml"))
    parser.add_argument("--snow-config", type=Path, default=default_snow_config())
    parser.add_argument("--schema", default="SILVER")
    parser.add_argument("--warehouse", default="B3_MARKET_WH")
    parser.add_argument("--role", default="B3_MARKET_INGEST_ROLE")
    parser.add_argument("--check-dbt", action="store_true")
    parser.add_argument("--check-snow", action="store_true")
    return parser.parse_args()


def read_secret(client: object, vault: str, name: str) -> str:
    try:
        response = client.get_secret_bundle_by_name(secret_name=name, vault_id=vault, stage="CURRENT")
        return base64.b64decode(response.data.secret_bundle_content.content, validate=True).decode("utf-8")
    except Exception as exc:
        raise ValueError(f"Could not retrieve or decode secret {name} ({type(exc).__name__})") from None


def validate_connection(raw: str, key: str) -> tuple[dict, dict]:
    try:
        connection = json.loads(raw)
        if not isinstance(connection, dict):
            raise ValueError()
        extra = connection.get("extra", {})
        if isinstance(extra, str):
            extra = json.loads(extra)
        if not isinstance(extra, dict):
            raise ValueError()
        for value in (connection.get("login"), connection.get("password"), extra.get("account")):
            if not isinstance(value, str) or not value.strip() or any(c in value for c in "\r\n\x00"):
                raise ValueError()
        if "-----BEGIN ENCRYPTED PRIVATE KEY-----" not in key:
            raise ValueError()
        private_key = serialization.load_pem_private_key(key.encode(), password=connection["password"].encode())
        if not isinstance(private_key, rsa.RSAPrivateKey):
            raise ValueError()
    except (ValueError, TypeError, KeyError, UnicodeError):
        raise ValueError("Invalid connection JSON, account/login/passphrase, or encrypted RSA key and passphrase") from None
    return connection, extra


def validate_admin_connection(raw: str) -> dict[str, str]:
    """Validate and select the administrator's Snowflake CLI connection fields."""
    fields = ("account", "user", "password", "role", "host")
    try:
        connection = json.loads(raw)
        if not isinstance(connection, dict):
            raise ValueError()

        for field in fields:
            value = connection.get(field)
            if not isinstance(value, str) or not value.strip() or any(c in value for c in "\r\n\x00"):
                raise ValueError()
    except (ValueError, TypeError):
        raise ValueError("Invalid administrator connection JSON: account, user, password, role, and host are required") from None

    return {field: connection[field] for field in fields}


def checked_path(path: Path) -> Path:
    path = path.expanduser().absolute()
    if path.is_symlink():
        raise ValueError(f"Refusing symlink output: {path}")
    resolved = path.resolve()
    if resolved.is_relative_to(ROOT):
        result = subprocess.run(["git", "check-ignore", "-q", str(resolved)], cwd=ROOT, check=False)
        if result.returncode != 0:
            raise ValueError(f"Output within the repository must be Git-ignored: {resolved}")
    return resolved


def read_file(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def set_airflow_value(original: str, name: str, value: str) -> str:
    """Update a single dotenv entry while preserving unrelated settings."""
    lines = original.splitlines(keepends=True)
    pattern = rf"^\s*(?:export\s+)?{re.escape(name)}\s*="
    matches = [i for i, line in enumerate(lines) if re.match(pattern, line)]
    if len(matches) > 1:
        raise ValueError(f"Multiple {name} entries in Airflow env")

    entry = f"{name}={value}\n"
    if matches:
        i = matches[0]
        existing = lines[i].split("=", 1)[1].strip()
        if existing.startswith(('"', "'")) and not existing.endswith(existing[0]):
            raise ValueError(f"Cannot safely replace multiline {name} in Airflow env")

        lines[i] = entry
        if i and any(marker in lines[i - 1] for marker in (MARKER, *OLD_MARKERS)):
            lines[i - 1] = f"# {MARKER}\n"
        else:
            lines.insert(i, f"# {MARKER}\n")
    else:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"

        lines.extend([f"# {MARKER}\n", entry])

    return "".join(lines)


def airflow_content(original: str, connection: dict, database: str) -> str:
    # Compose expands dollars even inside quoted dotenv values.
    value = json.dumps(json.dumps(connection, separators=(",", ":"), ensure_ascii=True)).replace("$", "$$")
    content = set_airflow_value(original, "AIRFLOW_CONN_SNOWFLAKE", value)
    return set_airflow_value(content, "MARKET_APP_SNOWFLAKE_DATABASE", database)


def mapping_entry(node: yaml.Node, name: str) -> yaml.Node | None:
    if not isinstance(node, yaml.MappingNode) or node.flow_style:
        raise ValueError("dbt profile must use block-style mappings")
    return next((v for k, v in node.value if k.value == name), None)


def select_dbt_target(content: str, name: str) -> str:
    """Set the active target without rewriting unrelated profile entries."""
    profile = mapping_entry(yaml.compose(content), "b3_market")
    if not isinstance(profile, yaml.MappingNode):
        raise ValueError("dbt b3_market profile must be a mapping")

    target_entry = next(((key, value) for key, value in profile.value if key.value == "target"), None)
    lines = content.splitlines(keepends=True)
    if target_entry is None:
        first_key = profile.value[0][0]
        indent = " " * first_key.start_mark.column
        lines.insert(first_key.start_mark.line, f"{indent}# {MARKER}\n{indent}target: {json.dumps(name)}\n")
        return "".join(lines)

    key, value = target_entry
    if (not isinstance(value, yaml.ScalarNode) or value.start_mark.line != value.end_mark.line
            or value.start_mark.line != key.start_mark.line or value.start_mark.index < key.end_mark.index):
        raise ValueError("Cannot safely replace the existing dbt target")

    line_number = value.start_mark.line
    line = lines[line_number]
    prefix = line[:value.start_mark.column]
    if prefix.endswith(":"):
        prefix += " "
    lines[line_number] = prefix + json.dumps(name) + line[value.end_mark.column:]
    indent = " " * key.start_mark.column
    if line_number and any(marker in lines[line_number - 1] for marker in (MARKER, *OLD_MARKERS)):
        lines[line_number - 1] = f"{indent}# {MARKER}\n"
    else:
        lines.insert(line_number, f"{indent}# {MARKER}\n")

    return "".join(lines)


def dbt_content(original: str, name: str, target: dict) -> str:
    parsed = yaml.safe_load(original) if original.strip() else {}
    if parsed is None:
        parsed = {}
    if not isinstance(parsed, dict):
        raise ValueError("dbt profiles must be a mapping")
    node = yaml.compose(original) if original.strip() else None
    profile = mapping_entry(node, "b3_market") if node else None
    outputs = mapping_entry(profile, "outputs") if profile else None
    selected = mapping_entry(outputs, name) if outputs else None
    if profile and not outputs:
        raise ValueError("Existing b3_market profile must contain an outputs mapping")
    dumped = yaml.safe_dump({name: target}, sort_keys=False, allow_unicode=True)
    lines = original.splitlines(keepends=True)
    if selected:
        key_node = next(k for k, v in outputs.value if v is selected)
        start, end = key_node.start_mark.line, selected.end_mark.line
        if selected.end_mark.column:
            end += 1
        indent = " " * key_node.start_mark.column
        replacement = f"{indent}# {MARKER}\n" + "".join(indent + line for line in dumped.splitlines(keepends=True))
        if start and any(marker in lines[start - 1] for marker in (MARKER, *OLD_MARKERS)):
            start -= 1
        lines[start:end] = [replacement]
    elif outputs:
        if outputs.end_mark.column:
            raise ValueError("Cannot safely append to dbt outputs")
        indent = " " * (outputs.start_mark.column if outputs.value else profile.start_mark.column + 4)
        replacement = f"{indent}# {MARKER}\n" + "".join(indent + line for line in dumped.splitlines(keepends=True))
        if outputs.end_mark.line and not lines[outputs.end_mark.line - 1].endswith("\n"):
            lines[outputs.end_mark.line - 1] += "\n"
        lines.insert(outputs.end_mark.line, replacement)
    else:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines.extend([
            f"# {MARKER}\nb3_market:\n  target: {json.dumps(name)}\n  outputs:\n    # {MARKER}\n",
            "".join("    " + line for line in dumped.splitlines(keepends=True)),
        ])
    result = select_dbt_target("".join(lines), name)
    yaml.safe_load(result)
    return result


def snow_content(original: str, name: str, values: dict, shared: bool = False) -> str:
    document = tomlkit.parse(original)
    if shared:
        connections = document
    else:
        if "connections" not in document:
            document["connections"] = tomlkit.table(is_super_table=True)
        connections = document["connections"]
    table = tomlkit.table()
    table.comment(MARKER)
    for key, value in values.items():
        table[key] = value
    connections[name] = table
    return tomlkit.dumps(document)


def write_all(contents: list[tuple[Path, str]]) -> None:
    staged = []
    try:
        for path, content in contents:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd, temporary = tempfile.mkstemp(prefix=".snowflake-setup-", dir=path.parent)
            staged.append((Path(temporary), path))
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        for temporary, path in staged:
            os.replace(temporary, path)
            print(f"Updated {path}")
    finally:
        for temporary, _ in staged:
            temporary.unlink(missing_ok=True)


def main() -> None:
    args = arguments()
    args.database = os.environ.get("MARKET_APP_SNOWFLAKE_DATABASE", "")
    if args.database not in {"B3_MARKET", "B3_MARKET_STAGING"}:
        raise ValueError("MARKET_APP_SNOWFLAKE_DATABASE must be set to B3_MARKET or B3_MARKET_STAGING")

    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.connection):
        raise ValueError("Connection name must contain only letters, numbers, underscores or hyphens")
    if args.connection.lower() == "b3_market_admin":
        raise ValueError("The b3_market_admin connection name is reserved for the administrator")

    if not all(value.strip() for value in (args.oci_profile, args.vault_ocid, args.database, args.schema, args.warehouse, args.role)):
        raise ValueError("Profile, vault OCID and Snowflake settings must not be empty")
    key_path, airflow_path, dbt_path, snow_path = map(checked_path, (args.key_path, args.airflow_env, args.dbt_profile, args.snow_config))
    if snow_path.name != "config.toml":
        raise ValueError("Snowflake configuration path must end in config.toml")
    shared_path = snow_path.parent / "connections.toml"
    shared = snow_path.name == "config.toml" and shared_path.exists()
    managed_snow_path = checked_path(shared_path) if shared else snow_path
    if len({key_path, airflow_path, dbt_path, managed_snow_path}) != 4:
        raise ValueError("Output paths must be distinct")
    if args.check_dbt and dbt_path.name != "profiles.yml":
        raise ValueError("dbt checks require a profile file named profiles.yml")
    auth_dir = (ROOT / "airflow/auth").resolve()
    if key_path.parent != auth_dir:
        raise ValueError(f"Key path must be directly inside {auth_dir} for the Airflow mount")
    import oci
    print("Retrieving OCI Vault secrets...", flush=True)
    try:
        config = oci.config.from_file(file_location=os.path.expanduser(args.oci_config), profile_name=args.oci_profile)
        client = oci.secrets.SecretsClient(config)
    except Exception as exc:
        raise ValueError(f"Could not initialize OCI client ({type(exc).__name__})") from None
    raw = read_secret(client, args.vault_ocid, args.config_secret)
    key = read_secret(client, args.vault_ocid, args.key_secret)
    admin_raw = read_secret(client, args.vault_ocid, args.admin_config_secret)
    print("Validating connections and encrypted key...", flush=True)
    connection, extra = validate_connection(raw, key)
    admin = validate_admin_connection(admin_raw)
    extra["private_key_file"] = f"/opt/airflow/auth/{key_path.name}"
    connection["extra"] = extra
    target = {"type": "snowflake", "account": extra["account"], "user": connection["login"], "private_key_path": str(key_path), "private_key_passphrase": connection["password"], "database": args.database, "schema": args.schema, "warehouse": args.warehouse, "role": args.role, "threads": 1}
    if any(token in value for value in target.values() if isinstance(value, str) for token in ("{{", "{%", "{#")):
        raise ValueError("dbt connection values cannot contain Jinja template delimiters")
    snow = {"account": extra["account"], "user": connection["login"], "authenticator": "SNOWFLAKE_JWT", "private_key_file": str(key_path), "private_key_passphrase": connection["password"], "database": args.database, "schema": args.schema, "warehouse": args.warehouse, "role": args.role}
    snow_config = snow_content(read_file(managed_snow_path), args.connection, snow, shared)
    snow_config = snow_content(snow_config, "b3_market_admin", admin, shared)
    contents = [(key_path, key), (airflow_path, airflow_content(read_file(airflow_path), connection, args.database)), (dbt_path, dbt_content(read_file(dbt_path), args.connection, target)), (managed_snow_path, snow_config)]
    print("Validation complete; preparing configuration updates.", flush=True)
    write_all(contents)
    print(f"Generated encrypted key (PEM cannot contain a managed comment): {key_path}")
    environment = os.environ.copy()
    environment.pop("PRIVATE_KEY_PASSPHRASE", None)
    checks = []
    if args.check_dbt:
        checks.append(("dbt", ["dbt", "debug", "--connection", "--project-dir", str(ROOT / "dbt"), "--profiles-dir", str(dbt_path.parent), "--target", args.connection]))
    if args.check_snow:
        environment["SNOWFLAKE_HOME"] = str(snow_path.parent)
        command = ["snow"]
        if snow_path.exists():
            command.extend(["--config-file", str(snow_path)])
        command.extend(["connection", "test", "--connection", args.connection])
        checks.append(("Snowflake CLI", command))
    for label, command in checks:
        print(f"Checking {label} connection...", flush=True)
        result = subprocess.run(command, env=environment, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if result.returncode:
            raise ValueError(f"{label} connection check failed (exit {result.returncode})")
        print(f"{label} connection check passed.")


if __name__ == "__main__":
    try:
        main()
    except (yaml.YAMLError, tomlkit.exceptions.TOMLKitError):
        print("Setup failed: invalid dbt YAML or Snowflake TOML configuration", file=sys.stderr)
        sys.exit(1)
    except (ValueError, OSError) as exc:
        print(f"Setup failed: {exc}", file=sys.stderr)
        sys.exit(1)
