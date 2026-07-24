"""
---
name: m1_00_ingest
description: Ingest the real 2026 tab-delimited summary; fail loud on holds, non-2026 formats, and drift.
version: 0.2
date: 2026-07-09
---

The load-bearing test: the tool reads the REAL 2026 primary summary
(tab-delimited, #FormatVersion 1, UTF-8). The retired 2024 comma/UTF-16 format
must now fail loud, not parse.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hi2026.ingest import (
    HoldError,
    IngestError,
    read_summary_bytes,
    read_summary_file,
)
from hi2026.schema import EXPECTED_SUMMARY_COLUMNS, detect_election_type


@pytest.mark.m1
def test_real_2026_primary_ingests(primary_2026_raw: Path) -> None:
    """Real 2026 primary: tab-delimited, party-segmented, schema-valid."""
    fieldnames, rows = read_summary_file(primary_2026_raw)
    assert tuple(fieldnames) == EXPECTED_SUMMARY_COLUMNS
    assert rows, "no data rows parsed from real 2026 file"
    assert detect_election_type(rows) == "primary"
    titles = {row["Contest Title"] for row in rows}
    assert any("U.S. Representative" in t for t in titles)


@pytest.mark.m1
def test_hold_placeholder_fails_loud() -> None:
    raw = b"Information will be posted at a later date.\n"
    with pytest.raises(HoldError):
        read_summary_bytes(raw)


@pytest.mark.m1
def test_missing_format_marker_fails_loud() -> None:
    raw = b"#Contest ID\tContest Title\n1\tfoo\n"
    with pytest.raises(IngestError):
        read_summary_bytes(raw)


@pytest.mark.m1
def test_retired_2024_comma_format_fails_loud() -> None:
    """Old 2024 comma CSV (no #FormatVersion marker) must not silently parse."""
    raw = b"#Contest ID,Contest Title,Contest Seq Nbr\n1,foo,1\n"
    with pytest.raises(IngestError):
        read_summary_bytes(raw)


@pytest.mark.m1
def test_utf16_bytes_fail_loud() -> None:
    """Old 2024 UTF-16 encoding must fail loud, not mis-decode."""
    raw = "#FormatVersion 1\n#Contest ID\tContest Title\n".encode("utf-16")
    with pytest.raises(IngestError):
        read_summary_bytes(raw)


@pytest.mark.m1
def test_missing_file_fails_loud(tmp_path: Path) -> None:
    with pytest.raises(IngestError):
        read_summary_file(tmp_path / "nope.txt")
