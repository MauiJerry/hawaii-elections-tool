"""
---
name: m6_00_selection
description: Load the Maui contest selection and filter the real 2026 feed; fail loud on bad selections.
version: 0.1
date: 2026-07-16
---

The selection layer is what makes the tool Maui-only. These tests prove it
loads the committed 31-contest list, filters the real feed to exactly those
contests, surfaces missing contests, and fails loud on a malformed or
mismatched selection.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hi2026.ingest import read_summary_file
from hi2026.selection import (
    SelectionError,
    filter_to_selection,
    load_selection,
)


@pytest.mark.m6
def test_load_real_selection(maui_selection_path: Path) -> None:
    sel = load_selection(maui_selection_path)
    assert len(sel) == 31
    # Maui Mayor is pinned to Contest ID 568; Kauai's 374 must NOT be present.
    assert "568" in sel
    assert "374" not in sel
    assert sel["568"].datalink_key == "Mayor-MAUI"


@pytest.mark.m6
def test_filter_real_feed_to_maui(
    maui_selection_path: Path, primary_2026_raw: Path
) -> None:
    """The real feed filters down to exactly the 31 Maui contests, 89 rows."""
    sel = load_selection(maui_selection_path)
    _fn, rows = read_summary_file(primary_2026_raw)
    kept, missing = filter_to_selection(rows, sel)
    assert missing == []
    assert len(kept) == 89
    kept_ids = {r["#Contest ID"] for r in kept}
    assert kept_ids == set(sel)
    # Kauai Mayor candidates (cid 374) must be excluded.
    assert all(r["#Contest ID"] != "374" for r in kept)


@pytest.mark.m6
def test_missing_contest_is_surfaced(
    maui_selection_path: Path, primary_2026_raw: Path
) -> None:
    """A selected Maui contest absent from the feed is reported, not silently dropped."""
    sel = load_selection(maui_selection_path)
    _fn, rows = read_summary_file(primary_2026_raw)
    dropped_id = "568"  # drop Maui Mayor from the feed
    partial = [r for r in rows if r["#Contest ID"] != dropped_id]
    kept, missing = filter_to_selection(partial, sel)
    assert dropped_id in missing
    assert all(r["#Contest ID"] != dropped_id for r in kept)


@pytest.mark.m6
def test_no_maui_contests_present_fails_loud(maui_selection_path: Path) -> None:
    """A feed with none of the selected contests must fail loud, not go empty."""
    sel = load_selection(maui_selection_path)
    foreign = [{"#Contest ID": "999999", "Candidate Name": "NOBODY"}]
    with pytest.raises(SelectionError):
        filter_to_selection(foreign, sel)


@pytest.mark.m6
def test_missing_file_fails_loud(tmp_path: Path) -> None:
    with pytest.raises(SelectionError):
        load_selection(tmp_path / "nope.csv")


@pytest.mark.m6
def test_wrong_columns_fail_loud(tmp_path: Path) -> None:
    bad = tmp_path / "bad.csv"
    bad.write_text("foo,bar\n1,2\n", encoding="utf-8")
    with pytest.raises(SelectionError):
        load_selection(bad)


@pytest.mark.m6
def test_duplicate_contest_id_fails_loud(tmp_path: Path) -> None:
    dup = tmp_path / "dup.csv"
    dup.write_text(
        "Contest ID,Contest Party,Contest Title,DataLink Key,DataLink Value\n"
        "568,NON,Mayor,Mayor-MAUI,Mayor\n"
        "568,NON,Mayor,Mayor-DUP,Mayor\n",
        encoding="utf-8",
    )
    with pytest.raises(SelectionError):
        load_selection(dup)
