"""
---
name: m7_00_report
description: The printable ODT results report writer - valid ODT, contest headings, vote-sorted rows; and the pipeline drops one on a new cycle.
version: 0.1
date: 2026-07-22
---
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hi2026.models import Candidate, Contest
from hi2026.report import REPORT_FILENAME, write_report_odt


def _contest() -> Contest:
    return Contest(
        contest_id="X1", contest_title="Test Office", contest_type="",
        contest_seq_nbr="", num_candidates=2, datalink_id="TestOffice",
        datalink_value="Test Office", bad_boi=10, percent_bad_boi=2.0,
    )


def _cands() -> list[Candidate]:
    return [
        Candidate(contest_id="X1", candidate_id="2", candidate_name="Bob B",
                  datalink_id="TestOffice-candidate-02", datalink_value="Bob BRAVO",
                  contest_title="Test Office", total_votes=190, percent_votes=38.0),
        Candidate(contest_id="X1", candidate_id="1", candidate_name="Alice A",
                  datalink_id="TestOffice-candidate-01", datalink_value="Alice ALPHA",
                  contest_title="Test Office", total_votes=300, percent_votes=60.0),
    ]


def _extract_text(path: Path) -> str:
    from odf.opendocument import load
    from odf import teletype
    from odf.text import P, H

    doc = load(str(path))
    parts = [teletype.extractText(e)
             for e in doc.getElementsByType(H) + doc.getElementsByType(P)]
    return "\n".join(parts)


@pytest.mark.m7
def test_write_report_odt_is_valid_and_has_content(tmp_path: Path) -> None:
    out = write_report_odt([_contest()], _cands(), tmp_path / REPORT_FILENAME,
                           title="Unit Test", timestamp="2026-01-01 00:00")
    assert out.is_file()
    assert out.stat().st_size > 0

    text = _extract_text(out)
    assert "Unit Test" in text          # title line
    assert "Test Office" in text        # contest heading (on-air display value)
    assert "Alice ALPHA" in text        # candidate on-air name
    assert "Bob BRAVO" in text
    assert "60.0%" in text              # computed percent rendered
    assert "Blank/Over/Invalid: 10" in text


@pytest.mark.m7
def test_report_rows_sorted_by_votes_desc(tmp_path: Path) -> None:
    out = write_report_odt([_contest()], _cands(), tmp_path / REPORT_FILENAME)
    text = _extract_text(out)
    # Alice (300) must render before Bob (190) despite input order.
    assert text.index("Alice ALPHA") < text.index("Bob BRAVO")


@pytest.mark.m7
def test_empty_contest_is_skipped(tmp_path: Path) -> None:
    """A contest with no candidates produces no heading (still a valid doc)."""
    out = write_report_odt([_contest()], [], tmp_path / REPORT_FILENAME)
    text = _extract_text(out)
    assert "Test Office" not in text


@pytest.mark.m7
def test_pipeline_drops_report_on_new_cycle(primary_2026_raw: Path, tmp_path: Path) -> None:
    """run_once writes the ODT report into the output folder when data is new."""
    from hi2026.config import Config
    from hi2026.pipeline import run_once

    cfg = Config(
        summary_url="http://unused", media_base_url="", election_type="primary",
        username="u", password="p", datalink_folder=tmp_path, printer_name="",
        sleep_minutes=10, one_shot=True, wait_for_real=True, actually_print=False,
        output_folder=tmp_path,
    )
    result = run_once(cfg, summary_file=primary_2026_raw, state_dir=tmp_path,
                      datalink_dir=tmp_path, report_dir=tmp_path)
    assert result.processed is True
    assert result.report_path is not None
    assert result.report_path.is_file()
    assert result.report_path.name == REPORT_FILENAME
