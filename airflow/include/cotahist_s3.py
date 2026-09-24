"""Immutable raw ZIP and manifest persistence in S3."""

from __future__ import annotations

import json
import hashlib
from datetime import datetime
from pathlib import Path

from include.cotahist_raw import SourceError, _source_period


def raw_key(name: str) -> str:
    year, daily = _source_period(name)
    if daily:
        day = datetime.strptime(daily, "%Y%m%d").date().isoformat()
        return f"raw/b3/cotahist/granularity=daily/trade_date={day}/{name}"
    return f"raw/b3/cotahist/granularity=annual/year={year}/{name}"


def _head(client, bucket: str, key: str) -> dict | None:
    try:
        return client.head_object(Bucket=bucket, Key=key)
    except Exception as exc:
        code = getattr(exc, "response", {}).get("Error", {}).get("Code")
        if code in ("404", "NoSuchKey", "NotFound"):
            return None
        raise


def _put_once(client, bucket: str, key: str, **kwargs) -> dict | None:
    try:
        return client.put_object(Bucket=bucket, Key=key, IfNoneMatch="*", **kwargs)
    except Exception as exc:
        code = getattr(exc, "response", {}).get("Error", {}).get("Code")
        if code in ("PreconditionFailed", "412", "ConditionalRequestConflict", "409"):
            return None
        raise


def upload_validated(manifest: dict, bucket: str, client=None) -> dict:
    """Write a validated ZIP once, recover a missing manifest, reject changed content."""
    if manifest.get("validation_status") != "passed":
        raise SourceError("refusing to upload an unvalidated archive")
    if client is None:
        import boto3

        client = boto3.client("s3")
    path = Path(manifest["archive_path"])
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != manifest["zip_sha256"]:
            raise SourceError(f"archive changed after validation: {path}")
    key = raw_key(manifest["archive_name"])
    digest = manifest["zip_sha256"]
    existing = _head(client, bucket, key)
    uploaded = False
    if existing is None:
        with path.open("rb") as source:
            result = _put_once(
                client, bucket, key, Body=source, ContentLength=manifest["zip_size_bytes"],
                ContentType="application/zip", ServerSideEncryption="AES256",
                Metadata={"sha256": digest},
            )
        uploaded = result is not None
        existing = _head(client, bucket, key)
    if existing is None:
        raise SourceError(f"S3 upload did not create {key}")
    if existing.get("Metadata", {}).get("sha256") != digest or existing["ContentLength"] != manifest["zip_size_bytes"]:
        raise SourceError(f"changed-content conflict at s3://{bucket}/{key}")
    version_id = existing.get("VersionId")
    manifest_key = key + ".manifest.json"
    stored = _head(client, bucket, manifest_key)
    if stored is None:
        document = {k: v for k, v in manifest.items() if k != "archive_path"}
        document.update({"s3_bucket": bucket, "s3_key": key, "s3_version_id": version_id})
        body = json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")
        _put_once(
            client, bucket, manifest_key, Body=body, ContentLength=len(body),
            ContentType="application/json", ServerSideEncryption="AES256",
            Metadata={"zip-sha256": digest},
        )
        stored = _head(client, bucket, manifest_key)
    if stored is None or stored.get("Metadata", {}).get("zip-sha256") != digest:
        raise SourceError(f"manifest conflict at s3://{bucket}/{manifest_key}")
    return {
        "s3_bucket": bucket, "s3_key": key, "s3_version_id": version_id,
        "manifest_key": manifest_key, "zip_sha256": digest,
        "detail_count": manifest["detail_count"], "line_count": manifest["line_count"],
        "uploaded": uploaded,
    }
