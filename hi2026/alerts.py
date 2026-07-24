"""
---
name: alerts
description: Operator notifications for the polling loop - prominent alert on new data, quiet heartbeat otherwise.
version: 0.1
date: 2026-07-23
---

The election-night loop (pipeline.run_loop) calls these on each cycle:

  * announce_new_data - PROMINENT: new results were processed and outputs
    rebuilt. Draws a banner and rings the terminal bell so the operator notices.
  * announce_heartbeat - QUIET: the poll ran and the State may have re-posted,
    but there is no new Maui data. One short line so you can see the loop is
    alive without any alarm.
  * announce_error - QUIET: a cycle failed (download/parse); the loop will retry.

Only the console + terminal-bell channel is enabled by default. Additional
channels (Windows toast, sound, a status file the Tricaster/ops can watch) are
provided as ready-to-enable helpers - see write_status_file and the ENABLING
OTHER CHANNELS note at the bottom.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

BELL = "\a"  # ASCII bell - rings the terminal on new data.
_WIDTH = 64  # banner rule width in characters

# An emitter is anything that takes a line of text (default: print). Tests inject
# a recorder; production uses print so the operator sees it on the console.
Emitter = Callable[[str], None]


def _clock() -> str:
    return datetime.now().strftime("%H:%M:%S")


def announce_new_data(result, cycle: int = 0, *, emit: Emitter = print) -> None:
    """PROMINENT alert: new results processed this cycle. Banner + terminal bell."""
    bar = "=" * _WIDTH
    changed = f"{result.num_contests} contests, {result.total_votes:,} votes"
    lines = [
        BELL + bar,
        f"  *** NEW RESULTS PROCESSED ***   {_clock()}"
        + (f"   (cycle {cycle})" if cycle else ""),
        f"  {changed}",
        f"  signature {result.signature[:12]}",
    ]
    if result.datalink_path:
        lines.append(f"  DataLink : {result.datalink_path}")
    if result.report_path:
        lines.append(f"  report   : {result.report_path}")
    if result.chart_count:
        lines.append(f"  charts   : {result.chart_count}")
    if result.pdf_applied:
        lines.append(f"  (votes from PDF fallback: {result.pdf_matched_contests} contests)")
    lines.append(bar)
    for line in lines:
        emit(line)
    # ENABLING OTHER CHANNELS (see note at bottom): uncomment as needed.
    # _windows_toast("Hawaii results updated", changed)
    # _play_sound()
    # write_status_file(result, Path("./status.json"))


def announce_heartbeat(result, cycle: int, *, emit: Emitter = print) -> None:
    """QUIET liveness line: poll ran, no new Maui data (state may have re-posted)."""
    emit(
        f"[{_clock()}] cycle {cycle}: poll OK - no change "
        f"(sig {result.signature[:8]}, {result.num_contests} Maui contests)"
    )


def announce_error(cycle: int, exc: BaseException, *, emit: Emitter = print) -> None:
    """QUIET line: this cycle failed; the loop will retry on the next interval."""
    emit(f"[{_clock()}] cycle {cycle}: poll FAILED, will retry - {exc}")


def write_status_file(result, path: Path) -> Path:
    """Write a small JSON status file the Tricaster operator / a dashboard can poll.

    Not called by default - enable it in announce_new_data (or the loop) if you
    want an external watcher. Kept side-effect-free otherwise.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated": datetime.now().isoformat(timespec="seconds"),
        "is_new": result.is_new,
        "signature": result.signature,
        "num_contests": result.num_contests,
        "total_votes": result.total_votes,
        "pdf_applied": result.pdf_applied,
        "chart_count": result.chart_count,
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# ENABLING OTHER CHANNELS
#
# Console + terminal bell is the only channel wired on by default (works over
# RDP/SSH, no dependencies). To add more, implement and call these from
# announce_new_data:
#
#   Windows toast  - pip install win11toast (or windows-toasts); then
#       def _windows_toast(title, msg):
#           from win11toast import toast
#           toast(title, msg)
#
#   Sound / chime  - Windows built-in, no dependency:
#       def _play_sound():
#           import winsound
#           winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
#       (or winsound.PlaySound(r"C:\path\to\chime.wav", winsound.SND_FILENAME))
#
#   Status file    - already implemented above as write_status_file().
# ---------------------------------------------------------------------------
