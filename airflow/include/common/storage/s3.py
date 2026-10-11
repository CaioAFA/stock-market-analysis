from typing import Any


def head(client: Any, bucket: str, key: str) -> dict[str, Any] | None:
    """Return S3 object metadata, or ``None`` when the key is absent."""
    try:
        return client.head_object(Bucket=bucket, Key=key)
    except Exception as exc:
        code = getattr(exc, "response", {}).get("Error", {}).get("Code")

        if code in ("404", "NoSuchKey", "NotFound"):
            return None

        raise