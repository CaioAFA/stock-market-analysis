"""Checks for lossless COTAHIST source-line preparation before Snowflake COPY."""

import json
import zipfile
from pathlib import Path

from include.common.cotahist import parse_source_fields
from include.cotahist.cotahist_bronze import _merge_lines_info, _write_numbered_lines


def record(record_type: str) -> str:
    """Build a source-shaped detail record with deliberately padded values."""
    chars = list(" " * 245)

    def put(start: int, value: str) -> None:
        chars[start : start + len(value)] = value

    put(0, record_type)
    if record_type == "01":
        put(2, "20260901")
        put(10, "02")
        put(12, "AÇÃO3")
        put(24, "010")
        put(27, "COMPANHIA")
        put(52, "BRL ")
        put(56, "0000000001234")
        put(152, "000000000000000123")
        put(230, "BRTEST000001")
    else:
        put(2, "COTAHIST.2026")
        put(15, "BOVESPA")
        put(23, "20260902")
        if record_type == "99":
            put(31, "00000000001")

    return "".join(chars)


def test_numbered_lines_preserve_header_detail_and_trailer(tmp_path: Path) -> None:
    name = "COTAHIST_D01092026.TXT"
    lines = [record("00"), record("01"), record("99")]
    archive_path = tmp_path / "source.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr(name, ("\r\n".join(lines) + "\r\n").encode("latin-1"))
    output = tmp_path / "lines.jsonl"
    assert _write_numbered_lines(archive_path, name, output) == 3
    parsed = [json.loads(line) for line in output.read_text().splitlines()]
    assert parsed == [
        {"line_number": number, "raw_line": line, **parse_source_fields(line)}
        for number, line in enumerate(lines, 1)
    ]
    assert parsed[0]["archive_identifier_raw"] == "COTAHIST.2026"
    assert parsed[1]["ticker_raw"] == "AÇÃO3       "
    assert parsed[1]["reference_currency_raw"] == "BRL "
    assert parsed[1]["open_price_raw"] == "0000000001234"
    assert parsed[1]["traded_quantity_raw"] == "000000000000000123"
    assert parsed[1]["isin_raw"] == "BRTEST000001"
    assert parsed[1]["generation_date_raw"] is None
    assert parsed[2]["declared_detail_count_raw"] == "00000000001"


def test_numbered_lines_preserve_utf8_fixed_width_fields(tmp_path: Path) -> None:
    name = "COTAHIST_D01092026.TXT"
    detail = record("01")
    detail = detail[:27] + "FROTA OCEÂNI" + detail[39:]
    archive_path = tmp_path / "source.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr(name, ("\r\n".join([record("00"), detail, record("99")]) + "\r\n").encode())
    output = tmp_path / "lines.jsonl"

    assert _write_numbered_lines(archive_path, name, output) == 3

    detail_line = json.loads(output.read_text().splitlines()[1])
    assert detail_line["raw_line"] == detail
    assert detail_line["ticker_raw"] == "AÇÃO3       "
    assert detail_line["issuer_name_raw"] == "FROTA OCEÂNI"


def test_merge_includes_lossless_source_fields() -> None:
    """Persist every parsed field with the source record's S3 identity."""
    statements: list[str] = []

    class Cursor:
        def execute(self, statement: str, parameters: tuple[str, str, str]) -> None:
            assert parameters == ("bucket", "key", "version")
            statements.append(statement)

    _merge_lines_info(Cursor(), {
        "s3_bucket": "bucket",
        "s3_key": "key",
        "s3_version_id": "version",
    })

    assert "TICKER_RAW" in statements[0]
    assert "source.TICKER_RAW" in statements[0]
    assert "DISTRIBUTION_NUMBER_RAW" in statements[0]
