"""Checks for the raw ingestion boundary using small source-shaped archives."""

from __future__ import annotations

import io
import zipfile
from datetime import date
from pathlib import Path

import pytest

from include.common.cotahist import NUMERIC_FIELDS, daily_B3_archive_name
from include.cotahist.cotahist_raw import (
    SourceError,
    download_archive,
    validate_archive,
)


def record(kind: str, year: int, day: str = "20260901", ticker: str = "ITUB4", count: int = 0) -> str:
    chars = list(" " * 245)

    def put(start: int, value: str) -> None:
        chars[start : start + len(value)] = value

    put(0, kind)
    if kind == "01":
        put(2, day)
        put(12, ticker)
        put(24, "010")
        for start, end in NUMERIC_FIELDS:
            put(start, "0" * (end - start))
        put(210, "0000001")
    else:
        put(2, f"COTAHIST.{year}")
        put(15, "BOVESPA")
        put(23, "20260902")
        if kind == "99":
            put(31, f"{count:011d}")
    return "".join(chars)


def make_zip(path: Path, lines: list[str], member_name: str | None = None) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(member_name or path.stem + ".TXT", "\r\n".join(lines) + "\r\n")


def check(path: Path) -> dict:
    return validate_archive(path, source_url="https://example.test/source", fetched_at_utc="2026-09-02T01:00:00-03:00")


def test_download_stages_bytes_without_returning_them(tmp_path: Path, monkeypatch) -> None:
    class Response(io.BytesIO):
        status = 200

    monkeypatch.setattr("urllib.request.urlopen", lambda request, timeout: Response(b"ZIP bytes"))
    result = download_archive("COTAHIST_D01092026.ZIP", tmp_path)
    assert Path(result["archive_path"]).read_bytes() == b"ZIP bytes"
    assert "ZIP bytes" not in str(result)


@pytest.mark.parametrize("trailer_count", [1, 3])
def test_daily_manifest_accepts_detail_or_total_trailer_count(
    tmp_path: Path, trailer_count: int
) -> None:
    path = tmp_path / daily_B3_archive_name(date(2026, 9, 1))
    lines = [
        record("00", 2026),
        record("01", 2026),
        record("99", 2026, count=trailer_count),
    ]
    make_zip(path, lines)
    manifest = check(path)
    assert manifest["line_count"] == 3
    assert manifest["detail_count"] == 1
    assert manifest["fetched_at_utc"] == "2026-09-02T04:00:00+00:00"
    assert manifest["validation_status"] == "passed"
    assert manifest["quality_findings"]["selected_cash_count"] == 1
    assert "BOVA11" in manifest["quality_findings"]["missing_selected_tickers"]


def test_daily_manifest_accepts_iso_date_member_name(tmp_path: Path) -> None:
    path = tmp_path / daily_B3_archive_name(date(2025, 12, 30))
    lines = [
        record("00", 2025, day="20251230"),
        record("01", 2025, day="20251230"),
        record("99", 2025, day="20251230", count=1),
    ]
    make_zip(path, lines, member_name="COTAHIST_D20251230.TXT")

    assert check(path)["member_name"] == "COTAHIST_D20251230.TXT"


def test_daily_manifest_accepts_utf8_fixed_width_text(tmp_path: Path) -> None:
    path = tmp_path / daily_B3_archive_name(date(2026, 9, 1))
    detail = record("01", 2026)
    detail = detail[:27] + "FROTA OCEÂNI" + detail[39:]
    lines = [record("00", 2026), detail, record("99", 2026, count=1)]
    make_zip(path, lines)

    assert len(detail) == 245
    assert len(detail.encode()) == 246
    assert check(path)["detail_count"] == 1


def test_daily_manifest_rejects_iso_date_member_name_for_other_day(tmp_path: Path) -> None:
    path = tmp_path / daily_B3_archive_name(date(2025, 12, 30))
    lines = [
        record("00", 2025, day="20251230"),
        record("01", 2025, day="20251230"),
        record("99", 2025, day="20251230", count=1),
    ]
    make_zip(path, lines, member_name="COTAHIST_D20251231.TXT")

    with pytest.raises(SourceError, match="archive/member name mismatch"):
        check(path)


def test_annual_accepts_repeated_and_unselected_tickers(tmp_path: Path) -> None:
    path = tmp_path / "COTAHIST_A2026.ZIP"
    lines = [record("00", 2026), record("01", 2026, ticker="OTHER3"),
             record("01", 2026, ticker="OTHER3"), record("99", 2026, count=2)]
    make_zip(path, lines)
    assert check(path)["line_count"] == 4


@pytest.mark.parametrize("change", ["count", "numeric", "date", "trailing"])
def test_bad_source_structure_is_rejected(tmp_path: Path, change: str) -> None:
    path = tmp_path / daily_B3_archive_name(date(2026, 9, 1))
    lines = [record("00", 2026), record("01", 2026), record("99", 2026, count=1)]
    if change == "count":
        lines[-1] = record("99", 2026, count=2)
    elif change == "numeric":
        lines[1] = lines[1][:56] + "X" + lines[1][57:]
    elif change == "date":
        lines[1] = lines[1][:2] + "20260902" + lines[1][10:]
    else:
        lines.append(record("01", 2026))
    make_zip(path, lines)
    with pytest.raises(SourceError):
        check(path)
