"""Raw S3 keys, safe replay, and changed-content conflict checks."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pytest

from include.cotahist.cotahist_raw import SourceError
from include.cotahist.cotahist_s3 import (
    download_raw,
    raw_key,
    read_manifest,
    record_rejection,
    upload_validated,
)


class Missing(Exception):
    response = {"Error": {"Code": "404"}}


class MemoryS3:
    def __init__(self) -> None:
        self.objects = {}
        self.put_count = 0

    def head_object(self, *, Bucket: str, Key: str) -> dict:
        try:
            obj = self.objects[(Bucket, Key)]
        except KeyError as exc:
            raise Missing() from exc
        return {"Metadata": obj["Metadata"], "ContentLength": len(obj["Body"]), "VersionId": "v1"}

    def put_object(self, *, Bucket: str, Key: str, IfNoneMatch: str, Body, **kwargs) -> dict:
        assert IfNoneMatch == "*"
        assert (Bucket, Key) not in self.objects
        data = Body.read() if hasattr(Body, "read") else Body
        self.objects[(Bucket, Key)] = {"Body": data, **kwargs}
        self.put_count += 1
        return {"VersionId": "v1"}

    def get_object(self, *, Bucket: str, Key: str, **kwargs) -> dict:
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)]["Body"])}


def test_raw_upload_is_immutable_and_replay_safe(tmp_path: Path) -> None:
    path = tmp_path / "COTAHIST_D01092026.ZIP"
    path.write_bytes(b"archive")
    manifest = {
        "archive_path": str(path), "archive_name": path.name,
        "zip_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "zip_size_bytes": path.stat().st_size, "detail_count": 1,
        "line_count": 3, "validation_status": "passed",
    }
    client = MemoryS3()
    first = upload_validated(manifest, "bucket", client)
    assert first["uploaded"] is True
    assert client.put_count == 2
    assert download_raw(first, tmp_path / "read-back.zip", client).read_bytes() == b"archive"
    assert read_manifest(first, client)["zip_sha256"] == manifest["zip_sha256"]
    assert upload_validated(manifest, "bucket", client)["uploaded"] is False
    assert client.put_count == 2
    assert raw_key(path.name) == "raw/b3/cotahist/granularity=daily/trade_date=2026-09-01/COTAHIST_D01092026.ZIP"
    assert raw_key("COTAHIST_A2025.ZIP") == "raw/b3/cotahist/granularity=annual/year=2025/COTAHIST_A2025.ZIP"

    path.write_bytes(b"different")
    changed = {**manifest, "zip_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
               "zip_size_bytes": path.stat().st_size}
    with pytest.raises(SourceError, match="changed-content conflict"):
        upload_validated(changed, "bucket", client)
    assert client.put_count == 2


def test_rejection_report_contains_reason_without_raw_zip(tmp_path: Path) -> None:
    client = MemoryS3()
    key = record_rejection(
        "bucket", name="COTAHIST_D01092026.ZIP", source_url="https://example.test/source",
        reason="bad trailer", run_id="test-run", client=client,
    )
    report = json.loads(client.objects[("bucket", key)]["Body"])
    assert report["reason"] == "bad trailer"
    assert key.startswith("rejected/")
    assert len(client.objects) == 1


def test_changed_file_after_validation_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "COTAHIST_A2025.ZIP"
    path.write_bytes(b"changed")
    manifest = {"archive_path": str(path), "archive_name": path.name,
                "zip_sha256": hashlib.sha256(b"original").hexdigest(),
                "zip_size_bytes": len(b"original"),
                "validation_status": "passed"}
    with pytest.raises(SourceError, match="changed after validation"):
        upload_validated(manifest, "bucket", MemoryS3())
