import base64
import sys
from types import SimpleNamespace

import pytest

from include.oci_vault import get_secret


@pytest.fixture
def fake_oci(monkeypatch):
    state = {"content": base64.b64encode(b"first").decode(), "calls": []}

    class Client:
        def __init__(self, config, **kwargs):
            state["client"] = (config, kwargs)

        def get_secret_bundle_by_name(self, **kwargs):
            state["calls"].append(kwargs)
            return SimpleNamespace(data=SimpleNamespace(secret_bundle_content=SimpleNamespace(content=state["content"])))

    fake = SimpleNamespace(
        config=SimpleNamespace(from_file=lambda **kwargs: kwargs),
        secrets=SimpleNamespace(SecretsClient=Client),
        auth=SimpleNamespace(signers=SimpleNamespace(InstancePrincipalsSecurityTokenSigner=lambda: "signer")),
    )
    monkeypatch.setitem(sys.modules, "oci", fake)
    monkeypatch.setenv("OCI_VAULT_OCID", "vault-id")
    monkeypatch.setenv("OCI_AUTH_MODE", "profile")
    return state


def test_profile_reads_current_value_each_time(fake_oci):
    assert get_secret("TELEGRAM_BOT_TOKEN") == "first"
    fake_oci["content"] = base64.b64encode(b"second").decode()
    assert get_secret("TELEGRAM_BOT_TOKEN") == "second"
    assert fake_oci["calls"][-1] == {"secret_name": "TELEGRAM_BOT_TOKEN", "vault_id": "vault-id", "stage": "CURRENT"}
    assert fake_oci["client"][0]["profile_name"] == "DEFAULT"


def test_instance_principal(fake_oci, monkeypatch):
    monkeypatch.setenv("OCI_AUTH_MODE", "instance_principal")
    assert get_secret("TELEGRAM_CHAT_ID") == "first"
    assert fake_oci["client"] == ({}, {"signer": "signer"})


def test_unapproved_and_missing_configuration(fake_oci, monkeypatch):
    with pytest.raises(ValueError, match="Unapproved"):
        get_secret("OTHER")
    assert not fake_oci["calls"]
    monkeypatch.delenv("OCI_VAULT_OCID")
    with pytest.raises(ValueError, match="OCI_VAULT_OCID"):
        get_secret("TELEGRAM_CHAT_ID")


@pytest.mark.parametrize("content", ["not base64!", base64.b64encode(b"  ").decode(), base64.b64encode(b"\xff").decode()])
def test_invalid_content(fake_oci, content):
    fake_oci["content"] = content
    with pytest.raises(ValueError):
        get_secret("TELEGRAM_BOT_TOKEN")


def test_failure_does_not_expose_error_details(fake_oci, monkeypatch):
    def fail(**kwargs):
        raise RuntimeError("sensitive details")

    sys.modules["oci"].config.from_file = fail
    with pytest.raises(RuntimeError, match="client setup failed.*RuntimeError") as error:
        get_secret("TELEGRAM_BOT_TOKEN")
    assert "sensitive details" not in str(error.value)


def test_service_error_reports_status_without_details(fake_oci, monkeypatch):
    class ServiceError(Exception):
        status = 404

    def fail(*args, **kwargs):
        raise ServiceError("sensitive details")

    monkeypatch.setattr(sys.modules["oci"].secrets.SecretsClient, "get_secret_bundle_by_name", fail)
    with pytest.raises(RuntimeError, match="ServiceError, HTTP 404") as error:
        get_secret("TELEGRAM_BOT_TOKEN")
    assert "sensitive details" not in str(error.value)
