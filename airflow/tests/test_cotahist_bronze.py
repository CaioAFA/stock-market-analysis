"""Checks for complete, ordered source-line transfer before Snowflake COPY."""

import json
import zipfile
from pathlib import Path

from include.cotahist.cotahist_bronze import _source_samples, _write_numbered_lines


def test_numbered_lines_preserve_header_detail_and_trailer(tmp_path: Path) -> None:
    name = "COTAHIST_D01092026.TXT"
    lines = ["00" + " " * 243, "01" + "é" + " " * 242, "99" + " " * 243]
    archive_path = tmp_path / "source.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr(name, ("\r\n".join(lines) + "\r\n").encode("latin-1"))
    output = tmp_path / "lines.jsonl"
    assert _write_numbered_lines(archive_path, name, output) == 3
    parsed = [json.loads(line) for line in output.read_text().splitlines()]
    assert parsed == [
        {"line_number": number, "raw_line": line}
        for number, line in enumerate(lines, 1)
    ]
    assert _source_samples(archive_path, name, 3) == [
        (number, line[:2], line) for number, line in enumerate(lines, 1)
    ]
