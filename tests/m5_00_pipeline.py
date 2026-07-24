"""
---
name: m5_00_pipeline
description: End-to-end one-cycle pipeline against the real 2026 file - new/unchanged gating, type mismatch, HOLD.
version: 0.1
date: 2026-07-09
---
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hi2026.config import Config
from hi2026.ingest import HoldError, IngestError
from hi2026.pipeline import format_report, run_loop, run_once
from hi2026.schema import SchemaError


class _RecordingAlerter:
    """Captures loop alerts so tests can assert new-data vs heartbeat vs error."""

    def __init__(self) -> None:
        self.new_data: list[int] = []
        self.heartbeats: list[int] = []
        self.errors: list[tuple[int, str]] = []

    def announce_new_data(self, result, cycle: int) -> None:
        self.new_data.append(cycle)

    def announce_heartbeat(self, result, cycle: int) -> None:
        self.heartbeats.append(cycle)

    def announce_error(self, cycle: int, exc: BaseException) -> None:
        self.errors.append((cycle, str(exc)))


def _cfg(election_type: str = "primary", *, generate_charts: bool = False) -> Config:
    return Config(
        summary_url="http://unused-in-dry-run",
        media_base_url="",
        election_type=election_type,
        username="u",
        password="p",
        datalink_folder=Path("./datalink"),
        printer_name="",
        sleep_minutes=10,
        one_shot=True,
        wait_for_real=True,
        actually_print=False,
        generate_charts=generate_charts,  # off by default: fast, no stray charts
    )


@pytest.mark.m5
def test_dryrun_real_2026_first_run_is_new(primary_2026_raw: Path, tmp_path: Path) -> None:
    result = run_once(
        _cfg(), summary_file=primary_2026_raw, state_dir=tmp_path, datalink_dir=tmp_path
    )
    assert result.election_type == "primary"
    assert result.num_contests > 0
    assert result.num_candidate_rows > 0
    assert result.is_new is True
    assert result.processed is True  # DataLink now built
    assert result.unmapped_candidates == []
    assert result.datalink_path is not None and result.datalink_path.is_file()
    # a report renders without error
    assert "cycle report" in format_report(result, dry_run=True)


@pytest.mark.m5
def test_datalink_file_has_expected_keys(primary_2026_raw: Path, tmp_path: Path) -> None:
    """The built DataLink file carries the broadcaster's contest/candidate keys."""
    result = run_once(
        _cfg(), summary_file=primary_2026_raw, state_dir=tmp_path, datalink_dir=tmp_path
    )
    text = result.datalink_path.read_text(encoding="utf-8")
    # contest header, party-split, blankover, candidate + VOTE/PCT keys
    assert "USHouse01-DEM,US House District 1 (D)" in text
    assert "USHouse01-DEM-blankover-COUNT" in text
    assert "USHouse01-DEM-candidate-01,Jennifer BOOKER,USHouse01-DEM-candidate-01-VOTE" in text
    # Maui Mayor (cid 568) present; Kauai names absent
    assert "Mayor-MAUI-candidate-01" in text
    assert "RAPOZO" not in text  # a Kauai-mayor candidate must not leak in


@pytest.mark.m5
def test_unchanged_run_does_not_rebuild(primary_2026_raw: Path, tmp_path: Path) -> None:
    first = run_once(
        _cfg(), summary_file=primary_2026_raw, state_dir=tmp_path, datalink_dir=tmp_path
    )
    second = run_once(
        _cfg(), summary_file=primary_2026_raw, state_dir=tmp_path, datalink_dir=tmp_path
    )
    assert first.processed is True
    assert second.processed is False  # unchanged -> no rebuild
    assert second.datalink_path is None


@pytest.mark.m5
def test_pipeline_filters_to_maui(primary_2026_raw: Path, tmp_path: Path) -> None:
    """run_once processes only the 31 Maui contests, but reports full feed size."""
    result = run_once(
        _cfg(), summary_file=primary_2026_raw, state_dir=tmp_path, datalink_dir=tmp_path
    )
    assert result.num_contests == 31
    assert result.num_candidate_rows == 89
    assert result.num_feed_contests == 136  # distinct Contest IDs (2 Mayors share a title)
    assert result.missing_maui_ids == []
    assert "Maui contests   : 31" in format_report(result, dry_run=True)


@pytest.mark.m5
def test_second_run_detects_no_change(primary_2026_raw: Path, tmp_path: Path) -> None:
    first = run_once(_cfg(), summary_file=primary_2026_raw, state_dir=tmp_path)
    second = run_once(_cfg(), summary_file=primary_2026_raw, state_dir=tmp_path)
    assert first.is_new is True
    assert second.is_new is False
    assert first.signature == second.signature


@pytest.mark.m5
def test_election_type_mismatch_fails_loud(primary_2026_raw: Path, tmp_path: Path) -> None:
    # File is a primary; config says general -> must fail loud.
    with pytest.raises(SchemaError):
        run_once(_cfg("general"), summary_file=primary_2026_raw, state_dir=tmp_path)


@pytest.mark.m5
def test_pdf_fallback_overlays_votes_and_writes_extras(
    primary_2026_raw: Path, statewide_results_pdf: Path, tmp_path: Path
) -> None:
    """With the PDF fallback on, run_once overlays real votes, writes summary.csv,
    and renders charts - all from an all-zero txt roster."""
    baseline = run_once(
        _cfg(), summary_file=primary_2026_raw, state_dir=tmp_path / "a",
        datalink_dir=tmp_path / "a", report_dir=tmp_path / "a",
    )
    assert baseline.total_votes == 0  # roster alone is all-zero

    result = run_once(
        _cfg(generate_charts=True),
        summary_file=primary_2026_raw,
        pdf_file=statewide_results_pdf,
        state_dir=tmp_path / "b",
        datalink_dir=tmp_path / "b",
        report_dir=tmp_path / "b",
    )
    assert result.pdf_applied is True
    assert result.pdf_matched_contests == 136
    assert result.total_votes > 0  # PDF supplied the votes
    assert result.chart_count > 0
    # spreadsheet-friendly summary.csv written next to the report
    summary_csv = tmp_path / "b" / "summary.csv"
    assert summary_csv in result.spreadsheet_csvs and summary_csv.is_file()
    assert "PDF votes overlaid" in result.note


@pytest.mark.m5
def test_pdf_fallback_missing_pdf_is_best_effort(
    primary_2026_raw: Path, tmp_path: Path
) -> None:
    """A missing/unreachable PDF must NOT fail the run - log and use txt data."""
    result = run_once(
        _cfg(), summary_file=primary_2026_raw,
        pdf_file=tmp_path / "does_not_exist.pdf",
        state_dir=tmp_path, datalink_dir=tmp_path, report_dir=tmp_path,
    )
    assert result.pdf_applied is False
    assert result.processed is True  # run still completed on txt data


@pytest.mark.m5
def test_hold_placeholder_propagates(tmp_path: Path) -> None:
    raw = b"Information will be posted at a later date.\n"
    with pytest.raises(HoldError):
        run_once(_cfg(), source_bytes=raw, state_dir=tmp_path)


@pytest.mark.m5
def test_missing_summary_file_fails_loud(tmp_path: Path) -> None:
    with pytest.raises(IngestError):
        run_once(_cfg(), summary_file=tmp_path / "nope.txt", state_dir=tmp_path)


@pytest.mark.m5
def test_single_cycle_cli_alerts_on_new(
    monkeypatch, tmp_path: Path, capsys, primary_2026_raw: Path
) -> None:
    """A single --once/dry-run cycle fires the same banner alert as a loop cycle."""
    monkeypatch.chdir(tmp_path)  # route ./output ./datalink ./state into tmp
    monkeypatch.setattr("hi2026.charts.generate_charts", lambda *a, **k: (0, 0))
    from hi2026.__main__ import main

    # Explicit --summary-file so the test does not depend on the ambient default.
    rc = main(["--dry-run", "--summary-file", str(primary_2026_raw),
               "--random", "--no-tricaster"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "NEW RESULTS PROCESSED" in out  # the loop-style banner, now on one cycle


@pytest.mark.m5
def test_run_loop_new_then_heartbeat(primary_2026_raw: Path, tmp_path: Path) -> None:
    """Cycle 1 (first sight of the data) alerts NEW; cycle 2 (identical) heartbeats."""
    rec = _RecordingAlerter()
    slept: list[float] = []
    cycles = run_loop(
        _cfg(),
        once=False,
        max_cycles=2,
        state_dir=tmp_path,
        sleep_fn=slept.append,
        alerter=rec,
        summary_file=primary_2026_raw,
        datalink_dir=tmp_path,
        report_dir=tmp_path,
    )
    assert cycles == 2
    assert rec.new_data == [1]      # new data on the first cycle only
    assert rec.heartbeats == [2]    # unchanged on the second -> quiet heartbeat
    assert rec.errors == []
    assert slept == [_cfg().sleep_minutes * 60]  # slept once, between the 2 cycles


@pytest.mark.m5
def test_random_votes_alerts_every_cycle(primary_2026_raw: Path, tmp_path: Path) -> None:
    """--random makes each cycle look new, so the new-data alert fires every time."""
    rec = _RecordingAlerter()
    run_loop(
        _cfg(), once=False, max_cycles=3, state_dir=tmp_path, sleep_fn=lambda _s: None,
        alerter=rec, random_votes=True,
        summary_file=primary_2026_raw, datalink_dir=tmp_path, report_dir=tmp_path,
    )
    assert rec.new_data == [1, 2, 3]  # every cycle is new
    assert rec.heartbeats == []


@pytest.mark.m5
def test_random_votes_produce_nonzero(primary_2026_raw: Path, tmp_path: Path) -> None:
    """The all-zero roster gains votes when --random is on."""
    result = run_once(
        _cfg(), summary_file=primary_2026_raw, random_votes=True,
        state_dir=tmp_path, datalink_dir=tmp_path, report_dir=tmp_path,
    )
    assert result.total_votes > 0
    assert result.pdf_applied is False  # random skips the PDF overlay


@pytest.mark.m5
def test_run_loop_once_is_single_cycle(primary_2026_raw: Path, tmp_path: Path) -> None:
    rec = _RecordingAlerter()
    slept: list[float] = []
    cycles = run_loop(
        _cfg(), once=True, state_dir=tmp_path, sleep_fn=slept.append, alerter=rec,
        summary_file=primary_2026_raw, datalink_dir=tmp_path, report_dir=tmp_path,
    )
    assert cycles == 1
    assert rec.new_data == [1]
    assert slept == []  # once -> never sleeps


@pytest.mark.m5
def test_run_loop_recovers_from_bad_cycle(tmp_path: Path) -> None:
    """A HOLD placeholder each cycle is alerted as an error and the loop continues."""
    rec = _RecordingAlerter()
    hold = b"Information will be posted at a later date.\n"
    cycles = run_loop(
        _cfg(), once=False, max_cycles=2, state_dir=tmp_path, sleep_fn=lambda _s: None,
        alerter=rec, source_bytes=hold,
    )
    assert cycles == 2            # did not crash on bad input
    assert len(rec.errors) == 2   # both cycles reported as recoverable errors
    assert rec.new_data == [] and rec.heartbeats == []
