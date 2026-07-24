"""
---
name: m0_00_smoke
description: Tripwire + smoke - package imports, schema validation, and primary/general detection (synthetic rows).
version: 0.2
date: 2026-07-09
---

Runs first (alphabetical) so a broken import or schema regression fails LOUD
before any richer test could mask it. Uses synthetic rows so it needs no data
files.
"""

from __future__ import annotations

import pytest

from hi2026 import schema
from hi2026.schema import (
    EXPECTED_SUMMARY_COLUMNS,
    SchemaError,
    detect_election_type,
    validate_summary_columns,
)


def _row(**overrides: str) -> dict[str, str]:
    """A summary row with every expected column present (blank by default)."""
    row = {col: "" for col in EXPECTED_SUMMARY_COLUMNS}
    row.update(overrides)
    return row


@pytest.mark.m0
def test_package_imports() -> None:
    from hi2026 import config, detect, ingest, models, retrieve  # noqa: F401

    assert schema.DATA_HEADER_PREFIX == "#Contest ID"
    assert schema.SUMMARY_DELIMITER == "\t"


@pytest.mark.m0
def test_expected_columns_validate() -> None:
    validate_summary_columns(list(EXPECTED_SUMMARY_COLUMNS))  # must not raise


@pytest.mark.m0
def test_detect_primary_from_party() -> None:
    rows = [_row(**{"Contest Party": "R"}), _row(**{"Contest Party": "D"})]
    assert detect_election_type(rows) == "primary"


@pytest.mark.m0
def test_detect_general_no_party() -> None:
    rows = [_row(**{"Contest Party": ""}), _row(**{"Contest Party": ""})]
    assert detect_election_type(rows) == "general"


@pytest.mark.m0
def test_schema_drift_fails_loud() -> None:
    with pytest.raises(SchemaError):
        validate_summary_columns(["#Contest ID", "Contest Title"])  # too few
    with pytest.raises(SchemaError):
        validate_summary_columns(None)


@pytest.mark.m0
def test_empty_rows_classification_fails_loud() -> None:
    with pytest.raises(SchemaError):
        detect_election_type([])
