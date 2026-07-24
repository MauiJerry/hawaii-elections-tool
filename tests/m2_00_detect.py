"""
---
name: m2_00_detect
description: Content-based is-it-new detector - order independence, change sensitivity, persistence, real 2026 data.
version: 0.1
date: 2026-07-09
---
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hi2026.detect import (
    evaluate,
    load_signature,
    results_signature,
    save_signature,
)
from hi2026.ingest import read_summary_file
from hi2026.schema import EXPECTED_SUMMARY_COLUMNS


def _row(contest_id: str, candidate_id: str, total: str) -> dict[str, str]:
    row = {col: "" for col in EXPECTED_SUMMARY_COLUMNS}
    row["#Contest ID"] = contest_id
    row["Candidate ID"] = candidate_id
    row["Total Votes"] = total
    return row


@pytest.mark.m2
def test_identical_rows_same_signature() -> None:
    rows = [_row("1", "1", "10"), _row("1", "2", "20")]
    assert results_signature(rows) == results_signature(list(rows))


@pytest.mark.m2
def test_row_order_does_not_matter() -> None:
    a = [_row("1", "1", "10"), _row("1", "2", "20")]
    b = [_row("1", "2", "20"), _row("1", "1", "10")]
    assert results_signature(a) == results_signature(b)


@pytest.mark.m2
def test_whitespace_noise_ignored() -> None:
    a = [_row("1", "1", "10")]
    b = [_row("1", "1", " 10 ")]
    assert results_signature(a) == results_signature(b)


@pytest.mark.m2
def test_vote_change_changes_signature() -> None:
    a = [_row("1", "1", "10")]
    b = [_row("1", "1", "11")]
    assert results_signature(a) != results_signature(b)


@pytest.mark.m2
def test_evaluate_new_when_no_previous() -> None:
    rows = [_row("1", "1", "10")]
    is_new, sig = evaluate(rows, None)
    assert is_new is True
    assert sig == results_signature(rows)


@pytest.mark.m2
def test_evaluate_not_new_when_unchanged() -> None:
    rows = [_row("1", "1", "10")]
    sig = results_signature(rows)
    is_new, new_sig = evaluate(rows, sig)
    assert is_new is False
    assert new_sig == sig


@pytest.mark.m2
def test_signature_persistence_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "state" / ".last_sig"
    assert load_signature(path) is None
    sig = results_signature([_row("1", "1", "10")])
    save_signature(path, sig)
    assert load_signature(path) == sig


@pytest.mark.m2
def test_real_2026_stable_but_sensitive(primary_2026_raw: Path) -> None:
    _, rows = read_summary_file(primary_2026_raw)
    sig1 = results_signature(rows)
    # Re-reading the same file yields the same signature (no false "new").
    _, rows2 = read_summary_file(primary_2026_raw)
    assert results_signature(rows2) == sig1
    # Bumping a single vote count flips it.
    rows2[0]["Total Votes"] = str(int(rows2[0].get("Total Votes") or 0) + 1)
    assert results_signature(rows2) != sig1
