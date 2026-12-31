"""Tests for local database selection and Airflow dotenv updates."""

import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "setup_local.py"
spec = importlib.util.spec_from_file_location("setup_local", SCRIPT)
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class LocalSetupTests(unittest.TestCase):
    def test_airflow_content_adds_database_and_preserves_other_entries(self):
        result = setup.airflow_content("UNRELATED=kept", {"login": "example"}, "B3_MARKET_STAGING")
        self.assertIn("UNRELATED=kept\n", result)
        self.assertIn("MARKET_APP_SNOWFLAKE_DATABASE=B3_MARKET_STAGING\n", result)
        self.assertIn("AIRFLOW_CONN_SNOWFLAKE=", result)
        self.assertEqual(result, setup.airflow_content(result, {"login": "example"}, "B3_MARKET_STAGING"))

    def test_airflow_content_updates_both_entries_and_legacy_marker(self):
        previous = (
            "# Managed by scripts/snowflake_vault/setup_snowflake_vault.py\n"
            "AIRFLOW_CONN_SNOWFLAKE=old\n"
            "export MARKET_APP_SNOWFLAKE_DATABASE=B3_MARKET\n"
            "UNRELATED=keep\n"
        )
        result = setup.airflow_content(previous, {"login": "new"}, "B3_MARKET_STAGING")
        self.assertIn("MARKET_APP_SNOWFLAKE_DATABASE=B3_MARKET_STAGING\n", result)
        self.assertNotIn("export MARKET_APP_SNOWFLAKE_DATABASE", result)
        self.assertNotIn("setup_snowflake_vault.py", result)
        self.assertIn("UNRELATED=keep\n", result)

    def test_previous_local_setup_marker_is_migrated(self):
        previous = "# Managed by scripts/snowflake_vault/setup_local.py\nAIRFLOW_CONN_SNOWFLAKE=old\n"
        result = setup.airflow_content(previous, {}, "B3_MARKET")
        self.assertNotIn("scripts/snowflake_vault/setup_local.py", result)
        self.assertIn(setup.MARKER, result)

    def test_duplicate_database_entries_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Multiple MARKET_APP_SNOWFLAKE_DATABASE"):
            setup.airflow_content("MARKET_APP_SNOWFLAKE_DATABASE=B3_MARKET\nexport MARKET_APP_SNOWFLAKE_DATABASE=B3_MARKET\n", {}, "B3_MARKET")

    def test_multiline_database_entry_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "multiline MARKET_APP_SNOWFLAKE_DATABASE"):
            setup.airflow_content("MARKET_APP_SNOWFLAKE_DATABASE='broken\nline'\n", {}, "B3_MARKET")

    def test_missing_or_invalid_environment_stops_before_access_or_writes(self):
        for value in (None, "", "invalid"):
            with self.subTest(value=value), patch.dict(os.environ, {}, clear=True), \
                 patch.object(sys, "argv", [str(SCRIPT), "--oci-profile", "p", "--vault-ocid", "v"]), \
                 patch.object(setup, "checked_path") as checked_path, \
                 patch.object(setup, "read_secret") as read_secret, \
                 patch.object(setup, "write_all") as write_all:
                if value is not None:
                    os.environ["MARKET_APP_SNOWFLAKE_DATABASE"] = value
                with self.assertRaisesRegex(ValueError, "MARKET_APP_SNOWFLAKE_DATABASE"):
                    setup.main()
                checked_path.assert_not_called()
                read_secret.assert_not_called()
                write_all.assert_not_called()

    def test_main_uses_environment_for_every_client(self):
        for database in ("B3_MARKET", "B3_MARKET_STAGING"):
            with self.subTest(database=database), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                args = [str(SCRIPT), "--oci-profile", "p", "--vault-ocid", "v",
                        "--airflow-env", str(root / "airflow.env"),
                        "--dbt-profile", str(root / "profiles.yml"),
                        "--snow-config", str(root / "config.toml")]
                oci = SimpleNamespace(config=SimpleNamespace(from_file=lambda **kwargs: {}),
                                      secrets=SimpleNamespace(SecretsClient=lambda config: object()))
                connection = {"login": "user", "password": "password"}
                extra = {"account": "account"}
                with patch.dict(os.environ, {"MARKET_APP_SNOWFLAKE_DATABASE": database}), \
                     patch.dict(sys.modules, {"oci": oci}), patch.object(sys, "argv", args), \
                     patch.object(setup, "read_secret", side_effect=["connection", "key", json.dumps({"account": "admin-account", "user": "admin-user", "password": "admin-password", "role": "ACCOUNTADMIN", "host": "host"})]), \
                     patch.object(setup, "validate_connection", return_value=(connection, extra)), \
                     patch.object(setup, "write_all") as write_all:
                    setup.main()

                contents = dict(write_all.call_args.args[0])
                self.assertIn(f"MARKET_APP_SNOWFLAKE_DATABASE={database}\n", contents[root / "airflow.env"])
                self.assertEqual(setup.yaml.safe_load(contents[root / "profiles.yml"])["b3_market"]["outputs"]["b3_market"]["database"], database)
                snow = setup.tomlkit.parse(contents[root / "config.toml"])["connections"]
                self.assertEqual(snow["b3_market"]["database"], database)
                self.assertEqual(dict(snow["b3_market_admin"]), {"account": "admin-account", "user": "admin-user", "password": "admin-password", "role": "ACCOUNTADMIN", "host": "host"})
                self.assertNotIn("admin-password", contents[root / "airflow.env"])
                self.assertNotIn("admin-password", contents[root / "profiles.yml"])

    def test_admin_connection_validation_and_no_secret_in_errors(self):
        valid = {"account": "a", "user": "u", "password": "private-password", "role": "r", "host": "h"}
        self.assertEqual(setup.validate_admin_connection(json.dumps({**valid, "ignored": "x"})), valid)
        invalid = ["not json", "[]", json.dumps({**valid, "password": ""}),
                   json.dumps({key: value for key, value in valid.items() if key != "host"}),
                   json.dumps({**valid, "host": "x\nprivate-password"}),
                   json.dumps({**valid, "role": 42})]
        for raw in invalid:
            with self.subTest(raw_type=type(raw).__name__):
                with self.assertRaises(ValueError) as error:
                    setup.validate_admin_connection(raw)
                self.assertNotIn("private-password", str(error.exception))

    def test_snow_connections_preserve_unrelated_entries_in_both_layouts(self):
        admin = {"account": "a", "user": "u", "password": 'quote"$value', "role": "r", "host": "h"}
        for shared in (False, True):
            with self.subTest(shared=shared):
                original = '[other]\naccount="preserved"\n' if shared else '[connections.other]\naccount="preserved"\n'
                result = setup.snow_content(original, "b3_market", {"user": "svc"}, shared)
                result = setup.snow_content(result, "b3_market_admin", admin, shared)
                result = setup.snow_content(result, "b3_market_admin", admin, shared)
                parsed = setup.tomlkit.parse(result)
                connections = parsed if shared else parsed["connections"]
                self.assertEqual(connections["other"]["account"], "preserved")
                self.assertEqual(connections["b3_market"]["user"], "svc")
                self.assertEqual(dict(connections["b3_market_admin"]), admin)

    def test_main_updates_existing_shared_connections_file(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shared = root / "connections.toml"
            shared.write_text('[existing]\naccount = "kept"\n')
            args = [str(SCRIPT), "--oci-profile", "p", "--vault-ocid", "v", "--airflow-env", str(root / "airflow.env"),
                    "--dbt-profile", str(root / "profiles.yml"), "--snow-config", str(root / "config.toml")]
            oci = SimpleNamespace(config=SimpleNamespace(from_file=lambda **kwargs: {}),
                                  secrets=SimpleNamespace(SecretsClient=lambda config: object()))
            admin = {"account": "admin", "user": "user", "password": "password", "role": "ACCOUNTADMIN", "host": "host"}
            with patch.dict(os.environ, {"MARKET_APP_SNOWFLAKE_DATABASE": "B3_MARKET"}), \
                 patch.dict(sys.modules, {"oci": oci}), patch.object(sys, "argv", args), \
                 patch.object(setup, "read_secret", side_effect=["connection", "key", json.dumps(admin)]), \
                 patch.object(setup, "validate_connection", return_value=({"login": "u", "password": "p"}, {"account": "a"})), \
                 patch.object(setup, "write_all") as write_all:
                setup.main()
            contents = dict(write_all.call_args.args[0])
            config = setup.tomlkit.parse(contents[shared])
            self.assertEqual(config["existing"]["account"], "kept")
            self.assertEqual(dict(config["b3_market_admin"]), admin)
            self.assertIn("b3_market", config)
            self.assertNotIn(root / "config.toml", contents)

    def test_write_all_keeps_admin_config_private(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.toml"
            content = setup.snow_content("", "b3_market_admin", {"password": "secret"})
            setup.write_all([(path, content)])
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(setup.tomlkit.parse(path.read_text())["connections"]["b3_market_admin"]["password"], "secret")

    def test_reserved_admin_connection_name_is_rejected_before_secret_access(self):
        with patch.dict(os.environ, {"MARKET_APP_SNOWFLAKE_DATABASE": "B3_MARKET"}), \
             patch.object(sys, "argv", [str(SCRIPT), "--oci-profile", "p", "--vault-ocid", "v", "--connection", "b3_market_admin"]), \
             patch.object(setup, "read_secret") as read_secret:
            with self.assertRaisesRegex(ValueError, "reserved"):
                setup.main()
            read_secret.assert_not_called()

    def test_missing_admin_secret_does_not_write_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            args = [str(SCRIPT), "--oci-profile", "p", "--vault-ocid", "v", "--airflow-env", str(root / "airflow.env"),
                    "--dbt-profile", str(root / "profiles.yml"), "--snow-config", str(root / "config.toml")]
            oci = SimpleNamespace(config=SimpleNamespace(from_file=lambda **kwargs: {}),
                                  secrets=SimpleNamespace(SecretsClient=lambda config: object()))
            with patch.dict(os.environ, {"MARKET_APP_SNOWFLAKE_DATABASE": "B3_MARKET"}), \
                 patch.dict(sys.modules, {"oci": oci}), patch.object(sys, "argv", args), \
                 patch.object(setup, "read_secret", side_effect=["connection", "key", ValueError("Secret unavailable")]), \
                 patch.object(setup, "write_all") as write_all:
                with self.assertRaisesRegex(ValueError, "Secret unavailable"):
                    setup.main()
                write_all.assert_not_called()

    def test_database_cli_option_cannot_bypass_environment_requirement(self):
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(sys, "argv", [str(SCRIPT), "--oci-profile", "p", "--vault-ocid", "v", "--database", "B3_MARKET"]):
            with self.assertRaises(SystemExit):
                setup.main()


if __name__ == "__main__":
    unittest.main()
