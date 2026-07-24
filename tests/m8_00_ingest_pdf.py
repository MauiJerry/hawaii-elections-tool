"""
---
name: m8_00_ingest_pdf
description: PDF fallback ingest - parse the statewide results PDF and overlay real votes onto the roster, matched by candidate name set.
version: 0.1
date: 2026-07-22
---

The fallback path exists because the State's summary.txt feed was confirmed
all-zero during the 2026 test window while the media-results PDF carried real
votes. These tests prove the PDF parses, its contests join to the roster by
candidate-name set (title-independent), and the overlaid votes land on the right
Contest/Candidate rows with the correct totals.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hi2026 import ingest, ingest_pdf, mapping, selection
from hi2026.ingest_pdf import PdfIngestError
from hi2026.pipeline import DEFAULT_CANDIDATE_KEY_PATH


@pytest.mark.m8
def test_parse_statewide_pdf_yields_contests(statewide_results_pdf: Path) -> None:
    lines = ingest_pdf.extract_lines(statewide_results_pdf)
    contests = ingest_pdf.parse_pdf_contests(lines)
    # Statewide primary has many partisan + county contests, each with candidates.
    assert len(contests) > 100
    assert all(c.candidates for c in contests)
    # The combined one-line vote form ("18 100.0%") must parse to an int.
    assert any(v > 0 for c in contests for _name, v in c.candidates)


@pytest.mark.m8
def test_overlay_matches_every_pdf_contest(
    primary_2026_raw: Path, statewide_results_pdf: Path
) -> None:
    """Candidate-set matching resolves every PDF contest to a roster Contest ID."""
    _fn, rows = ingest.read_summary_file(primary_2026_raw)
    result = ingest_pdf.overlay_pdf_votes(rows, statewide_results_pdf)
    assert result.unmatched_pdf_contests == []
    assert result.nonzero_candidate_rows > 0


@pytest.mark.m8
def test_overlay_feeds_correct_maui_tallies(
    primary_2026_raw: Path,
    statewide_results_pdf: Path,
    maui_selection_path: Path,
) -> None:
    """Overlaid PDF votes flow through selection + mapping to correct tallies."""
    _fn, rows = ingest.read_summary_file(primary_2026_raw)
    ingest_pdf.overlay_pdf_votes(rows, statewide_results_pdf)

    sel = selection.load_selection(maui_selection_path)
    maui_rows, missing = selection.filter_to_selection(rows, sel)
    assert missing == []
    cand_key = mapping.load_candidate_key(DEFAULT_CANDIDATE_KEY_PATH)
    contests, candidates, _unmapped = mapping.build_models(maui_rows, sel, cand_key)
    assert len(contests) == 31

    gov = next(c for c in contests if c.datalink_id == "Governor-DEM")
    green = next(
        c for c in candidates
        if c.contest_id == gov.contest_id and "GREEN" in c.candidate_name
    )
    # Concrete fixture values: Josh GREEN leads the Governor (D) primary.
    assert green.total_votes == 143
    assert green.percent_votes == pytest.approx(59.1, abs=0.1)


@pytest.mark.m8
def test_write_pdf_csv(statewide_results_pdf: Path, tmp_path: Path) -> None:
    """The PDF converts to a flat CSV with clean titles and correct tallies."""
    import csv

    out = tmp_path / "statewide.csv"
    n = ingest_pdf.write_pdf_csv(statewide_results_pdf, out)
    assert n > 100
    with out.open(newline="", encoding="utf-8") as handle:
        records = list(csv.DictReader(handle))
    # Party suffix is stripped from the title; party has its own column.
    green = next(r for r in records
                 if r["Name"] == "GREEN, Josh" and r["Party"] == "D")
    assert green["Contest Title"] == "Governor"
    assert green["Votes"] == "143"
    assert green["Percent"] == "59.1"
    # Each contest contributes its Blank + Over rows.
    assert any(r["Entry Type"] == "Blank" for r in records)
    assert any(r["Entry Type"] == "Over" for r in records)


@pytest.mark.m8
def test_write_full_summary_csv(
    statewide_results_pdf: Path, primary_2026_raw: Path, tmp_path: Path
) -> None:
    """Full 21-column schema CSV = roster IDs/structure + real PDF votes."""
    import csv

    from hi2026 import schema

    out = tmp_path / "full.csv"
    n = ingest_pdf.write_full_summary_csv(statewide_results_pdf, primary_2026_raw, out)
    assert n > 0
    with out.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        assert tuple(reader.fieldnames or ()) == schema.EXPECTED_SUMMARY_COLUMNS
        rows = list(reader)
    green = next(r for r in rows
                 if r["Candidate Name"] == "GREEN, Josh" and r["Contest Party"] == "D")
    # Roster supplies the IDs the PDF lacks; PDF supplies the votes.
    assert green["#Contest ID"] == "377"
    assert green["Total Votes"] == "143"


@pytest.mark.m8
def test_missing_pdf_fails_loud(tmp_path: Path) -> None:
    with pytest.raises(PdfIngestError):
        ingest_pdf.overlay_pdf_votes([], tmp_path / "nope.pdf")

    with pytest.raises(PdfIngestError):
        ingest_pdf.write_pdf_csv(tmp_path / "nope.pdf", tmp_path / "out.csv")


@pytest.mark.m8
def test_combined_value_line_parses() -> None:
    """A one-line 'votes pct' entry is read as its integer vote count."""
    lines = ["Some Office - D", "TODD, Christopher L.T.", "18 100.0%",
             "Blank Votes:", "0", "0.0%", "Over Votes:", "0", "0.0%"]
    contests = ingest_pdf.parse_pdf_contests(lines)
    assert len(contests) == 1
    assert contests[0].candidates == [("TODD, Christopher L.T.", 18)]
