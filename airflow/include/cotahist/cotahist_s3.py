"""Immutable COTAHIST raw objects, manifests, and rejection reports in S3."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from include.common.cotahist import raw_key
from include.cotahist.cotahist_raw import MAX_ZIP_BYTES, SourceError

from include.common.connections import s3_connection
from include.common.storage.s3 import head

LOGGER = logging.getLogger(__name__)


def _put_if_absent(client: Any, bucket: str, key: str, **kwargs: Any) -> bool:
    """Create one object and return whether this call wrote it."""
    try:
        client.put_object(Bucket=bucket, Key=key, IfNoneMatch="*", **kwargs)
        return True
    except Exception as exc:
        code = getattr(exc, "response", {}).get("Error", {}).get("Code")

        if code in ("PreconditionFailed", "412", "ConditionalRequestConflict", "409"):
            return False

        raise


def _validated_archive_path(manifest: dict[str, Any]) -> Path:
    """Return the validated local ZIP path after its size check."""
    if manifest.get("validation_status") != "passed":
        raise SourceError("refusing to upload an unvalidated archive")

    path = Path(manifest["archive_path"])

    if path.stat().st_size != manifest["zip_size_bytes"]:
        raise SourceError(f"archive changed after validation: {path}")

    return path


def _ensure_archive(
    client: Any, bucket: str, key: str, manifest: dict[str, Any], path: Path
) -> tuple[dict[str, Any], bool]:
    """Store the immutable ZIP when absent and verify its existing identity."""
    existing = head(client, bucket, key)
    uploaded = False

    if existing is None:
        with path.open("rb") as source:
            uploaded = _put_if_absent(
                client, bucket, key, Body=source, ContentLength=manifest["zip_size_bytes"],
                ContentType="application/zip", ServerSideEncryption="AES256",
        )
        existing = head(client, bucket, key)

    if existing is None:
        raise SourceError(f"S3 upload did not create {key}")

    if existing["ContentLength"] != manifest["zip_size_bytes"]:
        raise SourceError(f"changed-content conflict at s3://{bucket}/{key}")

    return existing, uploaded


def _ensure_manifest(
    client: Any, bucket: str, key: str, manifest: dict[str, Any], version_id: str | None
) -> str:
    """Store the immutable sidecar manifest when absent."""
    manifest_key = key + ".manifest.json"
    stored = head(client, bucket, manifest_key)

    if stored is None:
        document = {name: value for name, value in manifest.items() if name != "archive_path"}
        document.update({"s3_bucket": bucket, "s3_key": key, "s3_version_id": version_id})
        body = json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")
        _put_if_absent(
            client, bucket, manifest_key, Body=body, ContentLength=len(body),
            ContentType="application/json", ServerSideEncryption="AES256",
        )
        stored = head(client, bucket, manifest_key)

    if stored is None:
        raise SourceError(f"manifest conflict at s3://{bucket}/{manifest_key}")

    return manifest_key


def upload_validated(
    manifest: dict[str, Any], bucket: str, storage_client: Any | None = None
) -> dict[str, Any]:
    """Store one validated ZIP and return its immutable S3 reference.

    Example output: ``{"s3_key": "raw/.../COTAHIST_D01092026.ZIP", "uploaded": True, ...}``.
    """
    path = _validated_archive_path(manifest)
    key = raw_key(manifest["archive_name"])
    storage_client = s3_connection(storage_client)
    LOGGER.info("Persisting validated archive %s to s3://%s/%s", manifest["archive_name"], bucket, key)

    existing, uploaded = _ensure_archive(storage_client, bucket, key, manifest, path)
    version_id = existing.get("VersionId")
    manifest_key = _ensure_manifest(storage_client, bucket, key, manifest, version_id)

    reference = {
        "s3_bucket": bucket, "s3_key": key, "s3_version_id": version_id,
        "manifest_key": manifest_key,
        "detail_count": manifest["detail_count"], "line_count": manifest["line_count"],
        "uploaded": uploaded,
    }
    LOGGER.info(
        "%s raw archive s3://%s/%s and verified its manifest",
        "Uploaded" if uploaded else "Reused", bucket, key,
    )

    return reference


def read_manifest(
    reference: dict[str, Any], storage_client: Any | None = None
) -> dict[str, Any]:
    """Read the source manifest for an immutable S3 archive reference."""
    storage_client = s3_connection(storage_client)
    LOGGER.info("Reading raw manifest s3://%s/%s", reference["s3_bucket"], reference["manifest_key"])
    response = storage_client.get_object(Bucket=reference["s3_bucket"], Key=reference["manifest_key"])
    document = json.loads(response["Body"].read())

    return document


def download_raw(
    reference: dict[str, Any], destination: Path, storage_client: Any | None = None
) -> Path:
    """Fetch the preserved ZIP while enforcing the configured size limit."""
    storage_client = s3_connection(storage_client)
    request = {"Bucket": reference["s3_bucket"], "Key": reference["s3_key"]}

    if reference.get("s3_version_id"):
        request["VersionId"] = reference["s3_version_id"]

    LOGGER.info("Downloading raw archive s3://%s/%s", request["Bucket"], request["Key"])
    response = storage_client.get_object(**request)

    if response.get("ContentLength", 0) > MAX_ZIP_BYTES:
        raise SourceError(f"S3 archive exceeds {MAX_ZIP_BYTES} bytes: {request['Key']}")

    size = 0

    try:
        with destination.open("wb") as output:
            while chunk := response["Body"].read(1024 * 1024):
                size += len(chunk)
                if size > MAX_ZIP_BYTES:
                    raise SourceError(f"S3 archive exceeds {MAX_ZIP_BYTES} bytes: {request['Key']}")
                output.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise

    LOGGER.info("Downloaded raw archive %s (%s bytes)", request["Key"], size)

    return destination


def record_rejection(
    bucket: str,
    *,
    name: str,
    source_url: str,
    reason: str,
    run_id: str,
    client: Any | None = None,
) -> str:
    """Persist a failed source check without retaining invalid ZIP bytes.

    Returns a rejection-report key such as ``rejected/b3/cotahist/.../run.json``.
    """
    client = s3_connection(client)
    safe_run_id = quote(run_id, safe="")
    key = f"rejected/b3/cotahist/{name}/{safe_run_id}.json"
    document = {
        "archive_name": name, "source_url": source_url, "reason": reason,
        "run_id": run_id,
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    body = json.dumps(document, sort_keys=True).encode("utf-8")
    LOGGER.info("Recording COTAHIST rejection for %s at s3://%s/%s", name, bucket, key)

    _put_if_absent(
        client, bucket, key, Body=body, ContentLength=len(body),
        ContentType="application/json", ServerSideEncryption="AES256",
    )

    return key
