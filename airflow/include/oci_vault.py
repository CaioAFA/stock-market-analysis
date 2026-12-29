"""Read approved application secrets from OCI Vault at task execution time."""

import base64
import binascii
import os

from include.config import required_setting


VALID_SECRET_NAMES = frozenset({"TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"})


def get_secret(name: str) -> str:
    """Return the current value of an approved OCI Vault secret."""
    if name not in VALID_SECRET_NAMES:
        raise ValueError("Unapproved OCI Vault secret name")

    vault_id = required_setting("OCI_VAULT_OCID")
    mode = required_setting("OCI_AUTH_MODE")
    if mode not in {"profile", "instance_principal"}:
        raise ValueError("OCI_AUTH_MODE must be profile or instance_principal")

    import oci

    try:
        if mode == "profile":
            config = oci.config.from_file(
                file_location=os.environ.get("OCI_CONFIG_FILE", "~/.oci/config"),
                profile_name=os.environ.get("OCI_PROFILE", "DEFAULT"),
            )
            client = oci.secrets.SecretsClient(config)
        else:
            signer = oci.auth.signers.InstancePrincipalsSecurityTokenSigner()
            client = oci.secrets.SecretsClient({}, signer=signer)
    except Exception as exc:
        raise RuntimeError(
            f"OCI Vault client setup failed for {mode} authentication ({type(exc).__name__}); "
            "check the OCI profile, key path and permissions, or instance identity"
        ) from None

    try:
        response = client.get_secret_bundle_by_name(secret_name=name, vault_id=vault_id, stage="CURRENT")
    except Exception as exc:
        status = getattr(exc, "status", None)
        status_detail = f", HTTP {status}" if type(status) is int else ""
        raise RuntimeError(
            f"Unable to retrieve OCI Vault secret {name} ({type(exc).__name__}{status_detail}); "
            "check vault OCID, region, secret name and IAM permissions"
        ) from None

    try:
        content = response.data.secret_bundle_content.content
        value = base64.b64decode(content, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, TypeError, AttributeError):
        raise ValueError(f"OCI Vault secret {name} has invalid content") from None

    if not value.strip():
        raise ValueError(f"OCI Vault secret {name} is empty")

    return value
