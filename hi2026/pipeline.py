"""
---
name: pipeline
description: Orchestrate one processing cycle - obtain summary, ingest, detect election type + is-it-new, report.
version: 0.1
date: 2026-07-09
---

Wires the working stages into one cycle:

    (retrieve | local file) -> ingest -> detect type
        -> filter to Maui contests of interest -> detect is-new -> report

Only the Maui + statewide races Akaku broadcasts are processed: the parsed feed
is filtered to the contests in data/maui_contest_ids.csv (by Contest ID), and
both the stats and the is-it-new signature are computed on that subset - so an
update that only touches a non-Maui contest does not trigger a re-print.

The DataLink CSV and DOCX write stages are still not called: the per-candidate
key mapping (CandidateKey) remains separate. Until then a dry-run proves the
whole front half end-to-end against the real 2026 summary file.
"""

from __future__ import annotations

import csv
import io
import logging
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from datetime import datetime

from . import (
    alerts,
    datalink,
    delivery,
    detect,
    ingest,
    ingest_pdf,
    mapping,
    report,
    retrieve,
    schema,
    selection,
)
from .config import Config
from .delivery import DeliveryError

log = logging.getLogger(__name__)

PKG_DIR = Path(__file__).resolve().parent  # the hi2026 package directory
# Default data files (Maui contest selection + per-candidate Tricaster key map).
DEFAULT_SELECTION_PATH = PKG_DIR.parent / "data" / "maui_contest_ids.csv"
DEFAULT_CANDIDATE_KEY_PATH = PKG_DIR.parent / "data" / "CandidateKey.csv"


@dataclass
class PipelineResult:
    """Outcome of one processing cycle.

    num_contests / num_candidate_rows / total_votes describe the MAUI subset
    (the contests actually broadcast). num_feed_contests gives the full-feed
    contest count for context; missing_maui_ids lists selected Maui contests
    absent from this feed.
    """

    election_type: str
    num_contests: int
    num_candidate_rows: int
    total_votes: int
    is_new: bool
    signature: str
    processed: bool  # did we build the DataLink file this cycle?
    num_feed_contests: int = 0
    missing_maui_ids: list[str] = field(default_factory=list)
    unmapped_candidates: list[str] = field(default_factory=list)
    datalink_path: Path | None = None
    report_path: Path | None = None
    pdf_applied: bool = False  # did the PDF fallback overlay real votes?
    pdf_matched_contests: int = 0
    chart_count: int = 0
    spreadsheet_csvs: list[Path] = field(default_factory=list)
    tricaster_copied: bool = False
    printed: bool = False
    delivery_note: str = ""
    note: str = ""


def _to_int(value: str | None) -> int:
    try:
        return int((value or "").strip() or 0)
    except ValueError:
        return 0


def _stats(rows: list[dict[str, str]]) -> tuple[int, int, int]:
    """Return (num_contests, num_candidate_rows, total_votes)."""
    contests = {row.get("#Contest ID", "") for row in rows}
    total_votes = sum(_to_int(row.get("Total Votes")) for row in rows)
    return len(contests), len(rows), total_votes


def _tsv_bytes_to_csv(raw: bytes, out_csv: Path) -> None:
    """Save a tab-delimited State text file as a comma CSV a spreadsheet opens.

    The State serves summary.txt / media.txt as TSV; renaming to .csv is not
    enough for Excel to column-split. This re-emits proper RFC-4180 CSV with the
    same content so double-clicking the file lands columns correctly.
    """
    text = raw.decode("utf-8-sig", errors="replace")
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        for line in io.StringIO(text):
            writer.writerow(line.rstrip("\r\n").split("\t"))


def _save_bytes(raw: bytes, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(raw)


def inject_random_votes(rows: list[dict[str, str]]) -> None:
    """Overwrite the vote fields with random counts - a TEST aid, not for air.

    Each call produces different numbers, so in the polling loop every cycle
    looks like new data and the new-data alert (bell + banner) fires every time -
    which is exactly what you want when verifying alerts and on-air graphics
    without waiting on the State to post real results. Enabled by --random.
    """
    for row in rows:
        row["Total Votes"] = str(random.randint(50, 8000))
        row["Mail Blank Votes"] = str(random.randint(0, 150))
        row["In-Person Blank Votes"] = str(random.randint(0, 150))
        row["Mail Over Votes"] = str(random.randint(0, 40))
        row["In-Person Over Votes"] = str(random.randint(0, 40))


def run_once(
    cfg: Config,
    *,
    summary_file: Path | None = None,
    source_bytes: bytes | None = None,
    pdf_file: Path | None = None,
    pdf_bytes: bytes | None = None,
    media_bytes: bytes | None = None,
    state_dir: Path = Path("./state"),
    selection_path: Path | None = None,
    candidate_key_path: Path | None = None,
    datalink_dir: Path | None = None,
    report_dir: Path | None = None,
    build_outputs: bool = True,
    persist: bool = True,
    no_tricaster: bool = False,
    random_votes: bool = False,
) -> PipelineResult:
    """Run one processing cycle and return its result.

    Source precedence: source_bytes (in-memory) > summary_file (local, offline) >
    live HTTP download via retrieve.

    Args:
        cfg: Resolved configuration.
        summary_file: Read this local file instead of downloading (dry-run).
        source_bytes: Use these bytes directly (tests).
        state_dir: Where the is-it-new signature is persisted.
        selection_path: Maui contest-of-interest list. Defaults to
            data/maui_contest_ids.csv next to the package.
        candidate_key_path: CandidateKey mapping. Defaults to
            data/CandidateKey.csv next to the package.
        datalink_dir: Where the DataLink CSV is written. Defaults to
            cfg.datalink_folder.
        report_dir: Where the printable .odt report is written. Defaults to
            cfg.output_folder.
        build_outputs: When True and the data is new, build the DataLink file.
        persist: Save the new signature when the data is new.

    Returns:
        PipelineResult describing the Maui subset and whether it was new.

    Raises:
        ingest.IngestError / ingest.HoldError: On unreadable or HOLD input.
        schema.SchemaError: On column drift or an election-type mismatch.
        selection.SelectionError: On a missing/malformed selection file, or if
            none of the selected Maui contests appear in the feed.
        retrieve.RetrieveError: On a live-download failure.
    """
    if source_bytes is not None:
        raw = source_bytes
    elif summary_file is not None:
        path = Path(summary_file)
        if not path.is_file():
            raise ingest.IngestError(f"Summary file not found: {path}")
        raw = path.read_bytes()
    else:
        raw = retrieve.fetch_summary_bytes(cfg.summary_url, cfg.username, cfg.password)

    _fieldnames, rows = ingest.read_summary_bytes(raw)

    # TEST aid: replace the vote fields with random counts. Changes every call,
    # so each loop cycle looks new and the alert fires - for exercising alerts
    # and graphics without real State data. Skips the PDF overlay below.
    if random_votes:
        inject_random_votes(rows)

    live = source_bytes is None and summary_file is None
    out_dir_base = Path(report_dir) if report_dir is not None else cfg.output_folder
    dl_dir = Path(datalink_dir) if datalink_dir is not None else cfg.datalink_folder
    spreadsheet_csvs: list[Path] = []

    # Best-effort: save the raw summary feed as a spreadsheet-friendly CSV.
    try:
        summary_csv = out_dir_base / "summary.csv"
        _tsv_bytes_to_csv(raw, summary_csv)
        spreadsheet_csvs.append(summary_csv)
    except OSError as exc:  # never fail the run on a convenience export
        log.warning("Could not write summary.csv: %s", exc)

    # Best-effort: fetch + save the media (precinct) feed as media.csv.
    media_raw = media_bytes
    if media_raw is None and live and cfg.media_url:
        try:
            media_raw = retrieve.fetch_summary_bytes(
                cfg.media_url, cfg.username, cfg.password
            )
        except retrieve.RetrieveError as exc:
            log.warning("Could not download media feed: %s", exc)
    if media_raw is not None:
        try:
            media_csv = out_dir_base / "media.csv"
            _tsv_bytes_to_csv(media_raw, media_csv)
            spreadsheet_csvs.append(media_csv)
        except OSError as exc:
            log.warning("Could not write media.csv: %s", exc)

    # Best-effort PDF fallback: overlay real PDF votes onto the (often all-zero)
    # txt roster. If the PDF is unreachable or unparseable, log and carry on with
    # the txt data - never fail the run (Akaku election-night rule).
    pdf_applied = False
    pdf_matched = 0
    if cfg.use_pdf_fallback and not random_votes:
        pdf_src: Path | bytes | None = pdf_bytes
        if pdf_src is None and pdf_file is not None:
            pdf_src = Path(pdf_file)
        if pdf_src is None and live and cfg.results_pdf_url:
            try:
                pdf_src = retrieve.fetch_summary_bytes(
                    cfg.results_pdf_url, cfg.username, cfg.password
                )
                _save_bytes(pdf_src, cfg.download_folder / "results.pdf")
            except retrieve.RetrieveError as exc:
                log.warning("Could not download results PDF: %s", exc)
                pdf_src = None
        if pdf_src is not None:
            try:
                overlay = ingest_pdf.overlay_pdf_votes(rows, pdf_src)
                pdf_applied = overlay.nonzero_candidate_rows > 0
                pdf_matched = len(set(overlay.matched_contest_ids))
                log.info("PDF fallback: %d contests matched, %d nonzero rows",
                         pdf_matched, overlay.nonzero_candidate_rows)
            except ingest_pdf.PdfIngestError as exc:
                log.warning("PDF fallback failed, using txt data: %s", exc)

    detected = schema.detect_election_type(rows)
    schema.assert_election_type_matches(detected, cfg.election_type)

    # Filter to the Maui + statewide contests Akaku broadcasts, by Contest ID.
    sel = selection.load_selection(selection_path or DEFAULT_SELECTION_PATH)
    maui_rows, missing_ids = selection.filter_to_selection(rows, sel)

    num_feed_contests = len({row.get("#Contest ID", "") for row in rows})
    num_contests, num_rows, total_votes = _stats(maui_rows)

    # is-it-new is judged on the Maui subset only: a non-Maui update must not
    # force a re-print of the broadcast document.
    sig_path = Path(state_dir) / f"last_signature_{cfg.election_type}.txt"
    previous = detect.load_signature(sig_path)
    is_new, signature = detect.evaluate(maui_rows, previous)

    # Map the Maui rows to Contest/Candidate models (also surfaces any candidate
    # with no CandidateKey entry) so the report is honest every cycle.
    cand_key = mapping.load_candidate_key(candidate_key_path or DEFAULT_CANDIDATE_KEY_PATH)
    contests, candidates, unmapped = mapping.build_models(maui_rows, sel, cand_key)

    # Build the DataLink file AND the printable ODT report when the data is new.
    processed = False
    datalink_path: Path | None = None
    report_path: Path | None = None
    chart_count = 0
    if is_new and build_outputs:
        datalink_path = datalink.write_datalink(
            contests, candidates, Path(dl_dir) / "datalink.csv"
        )
        report_path = report.write_report_odt(
            contests,
            candidates,
            Path(out_dir_base) / report.REPORT_FILENAME,
            title=f"Hawaii 2026 {detected.capitalize()} Election - Maui Results",
            timestamp=datetime.now().strftime("%Y-%m-%d %H:%M"),
        )
        processed = True

        # Best-effort: render per-contest charts. A chart failure (missing
        # matplotlib, font, etc.) must not kill an election-night run.
        if cfg.generate_charts:
            try:
                from . import charts  # lazy: heavy import only when charting

                # Resolve the locked chart background; a relative path anchors to
                # the package root (2026_code) so it works from any CWD.
                background = None
                if cfg.chart_background:
                    background = Path(cfg.chart_background)
                    if not background.is_absolute():
                        background = PKG_DIR.parent / background
                n_pie, _n_bar = charts.generate_charts(
                    contests, candidates, Path(out_dir_base) / "charts",
                    background=background,
                )
                chart_count = n_pie
            except Exception as exc:  # noqa: BLE001 - never fail the run on charts
                log.warning("Chart generation failed (continuing): %s", exc)

    # Broadcast delivery (Tricaster copy + print). FAIL-LOUD: a configured step
    # that fails raises DeliveryError, which (a) surfaces immediately on a single
    # run, and (b) in the loop prevents the signature save below, so the next
    # cycle re-attempts the whole build + deliver rather than going silent.
    delivered = delivery.DeliveryResult(skipped_reason="no new data")
    if processed:
        delivered = delivery.deliver(
            cfg,
            datalink_path=datalink_path,
            report_path=report_path,
            charts_dir=Path(out_dir_base) / "charts",
            no_tricaster=no_tricaster,
        )

    note = "DataLink + report built" if processed else (
        "unchanged - no rebuild" if not is_new else "outputs disabled"
    )
    if pdf_applied:
        note += f"; PDF votes overlaid ({pdf_matched} contests)"
    if delivered.tricaster_copied or delivered.printed:
        note += f"; {delivered.note}"
    if unmapped:
        note += f"; {len(unmapped)} unmapped candidate(s)"

    if is_new and persist:
        detect.save_signature(sig_path, signature)

    return PipelineResult(
        election_type=detected,
        num_contests=num_contests,
        num_candidate_rows=num_rows,
        total_votes=total_votes,
        is_new=is_new,
        signature=signature,
        processed=processed,
        num_feed_contests=num_feed_contests,
        missing_maui_ids=missing_ids,
        unmapped_candidates=unmapped,
        datalink_path=datalink_path,
        report_path=report_path,
        pdf_applied=pdf_applied,
        pdf_matched_contests=pdf_matched,
        chart_count=chart_count,
        spreadsheet_csvs=spreadsheet_csvs,
        tricaster_copied=delivered.tricaster_copied,
        printed=delivered.printed,
        delivery_note=delivered.note,
        note=note,
    )


def format_report(result: PipelineResult, *, dry_run: bool) -> str:
    """Render a PipelineResult as a human-readable one-cycle report."""
    lines = [
        "=== HI Elections 2026 - cycle report ===",
        f"mode            : {'DRY-RUN (local file)' if dry_run else 'LIVE'}",
        f"election type   : {result.election_type}",
        f"feed contests   : {result.num_feed_contests}",
        f"Maui contests   : {result.num_contests}",
        f"candidate rows  : {result.num_candidate_rows}",
        f"total votes     : {result.total_votes:,}",
        f"new data?       : {'YES' if result.is_new else 'no (unchanged)'}",
        f"signature       : {result.signature[:16]}...",
        f"PDF fallback    : {f'applied ({result.pdf_matched_contests} contests)' if result.pdf_applied else 'not applied'}",
        f"built outputs?  : {'yes' if result.processed else 'NO'}",
        f"datalink file   : {result.datalink_path if result.datalink_path else '-'}",
        f"report file     : {result.report_path if result.report_path else '-'}",
        f"charts written  : {result.chart_count}",
        f"spreadsheet csv : {', '.join(str(p) for p in result.spreadsheet_csvs) or '-'}",
        f"delivery        : {result.delivery_note or '-'}",
        f"note            : {result.note}",
    ]
    if result.missing_maui_ids:
        lines.append(
            f"MISSING Maui IDs: {', '.join(result.missing_maui_ids)} "
            "(selected but absent from feed)"
        )
    if result.unmapped_candidates:
        lines.append(
            f"UNMAPPED cands  : {', '.join(result.unmapped_candidates)} "
            "(no CandidateKey entry)"
        )
    return "\n".join(lines)


# Errors that mean "try again next cycle", not "give up": a transient download
# failure, a momentarily bad/HOLD file, or schema drift the State may fix on the
# next post. A cycle raising one of these is logged/alerted and the loop goes on.
_RECOVERABLE = (
    retrieve.RetrieveError,
    ingest.IngestError,   # includes HoldError
    schema.SchemaError,
    DeliveryError,        # Tricaster/print down: alert loudly, retry next cycle
)


def run_loop(
    cfg: Config,
    *,
    once: bool | None = None,
    max_cycles: int | None = None,
    state_dir: Path = Path("./state"),
    sleep_fn: Callable[[float], None] = time.sleep,
    alerter=alerts,
    **run_once_kwargs,
) -> int:
    """Poll the State on cfg.sleep_minutes and process each cycle until stopped.

    This is the run-PERIODICALLY entry point (run_once is one cycle). Each cycle
    is best-effort: a recoverable failure (download/parse/schema/HOLD) is alerted
    quietly and retried on the next interval - the loop never crashes on bad
    input. Alerts are two-tier: a prominent banner + terminal bell when new data
    is processed, a quiet heartbeat line when the poll ran but nothing changed.

    Args:
        cfg: Resolved configuration (sleep_minutes, one_shot).
        once: Run a single cycle then return. Defaults to cfg.one_shot.
        max_cycles: Stop after this many cycles (mainly for tests).
        state_dir: Where the is-it-new signature is persisted across cycles.
        sleep_fn: Sleep function between cycles (injectable for tests).
        alerter: Object exposing announce_new_data / announce_heartbeat /
            announce_error (defaults to the alerts module; tests inject a fake).
        **run_once_kwargs: Passed through to run_once (e.g. offline pdf_file).

    Returns:
        The number of cycles executed.
    """
    once = cfg.one_shot if once is None else once
    interval = max(0, cfg.sleep_minutes) * 60
    cycle = 0
    try:
        while True:
            cycle += 1
            try:
                result = run_once(cfg, state_dir=state_dir, **run_once_kwargs)
            except _RECOVERABLE as exc:
                log.warning("cycle %d failed (will retry): %s", cycle, exc)
                alerter.announce_error(cycle, exc)
            else:
                if result.is_new:
                    alerter.announce_new_data(result, cycle)
                else:
                    alerter.announce_heartbeat(result, cycle)
            if once or (max_cycles is not None and cycle >= max_cycles):
                break
            sleep_fn(interval)
    except KeyboardInterrupt:
        log.info("run_loop interrupted after %d cycle(s); exiting.", cycle)
    return cycle
