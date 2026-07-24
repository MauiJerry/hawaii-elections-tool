"""
---
name: __main__
description: CLI entry point - run one processing cycle, dry-run against a local summary file or live download.
version: 0.1
date: 2026-07-09
---

Usage:
    python -m hi2026 --dry-run                     # local state_downloads/summary.txt
    python -m hi2026 --dry-run --summary-file PATH
    python -m hi2026                               # LIVE: loop per config (ONE_SHOT)
    python -m hi2026 --loop                        # force the polling loop
    python -m hi2026 --once                        # force a single live cycle
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from . import alerts, ingest, schema
from .config import ConfigError, load_config
from .delivery import DeliveryError
from .pipeline import format_report, run_loop, run_once
from .retrieve import RetrieveError

log = logging.getLogger(__name__)

PKG_DIR = Path(__file__).resolve().parent            # the hi2026 package directory
REPO_ROOT = PKG_DIR.parent.parent                    # repo root (two levels up)


def _find_dryrun_summary() -> Path:
    """First existing default --dry-run sample across the dev and public layouts.

    The private dev tree keeps captures in ``state_downloads/``; a standalone
    (public) checkout ships a sample under ``sample_data/``. Return whichever
    exists so ``--dry-run`` works out of the box in both.
    """
    for candidate in (
        REPO_ROOT / "state_downloads" / "summary.txt",        # private dev layout
        PKG_DIR.parent / "sample_data" / "summary_sample.txt",  # public layout
    ):
        if candidate.is_file():
            return candidate
    return REPO_ROOT / "state_downloads" / "summary.txt"


# Local file --dry-run reads when no --summary-file is given.
DEFAULT_DRYRUN_SUMMARY = _find_dryrun_summary()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hi2026",
        description="Hawaii 2026 election-results processing (one cycle).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Read a local summary file instead of downloading; build no outputs.",
    )
    parser.add_argument(
        "--summary-file",
        type=Path,
        default=None,
        help=f"Local summary file to ingest (dry-run default: {DEFAULT_DRYRUN_SUMMARY}).",
    )
    parser.add_argument(
        "--state-dir",
        type=Path,
        default=Path("./state"),
        help="Where the is-it-new signature is persisted (default ./state).",
    )
    loop_group = parser.add_mutually_exclusive_group()
    loop_group.add_argument(
        "--loop", action="store_true",
        help="Force the polling loop (overrides ONE_SHOT); poll every SLEEP_MINUTES.",
    )
    loop_group.add_argument(
        "--once", action="store_true",
        help="Force a single live cycle (overrides ONE_SHOT).",
    )
    parser.add_argument(
        "--no-tricaster",
        action="store_true",
        help="Skip broadcast delivery (Tricaster copy + print) - dev / manual-copy nights.",
    )
    parser.add_argument(
        "--random",
        action="store_true",
        help="TEST: inject random vote counts each cycle (fires the new-data alert "
        "every cycle; for verifying alerts/graphics without real data).",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="Enable INFO logging."
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    summary_file = args.summary_file
    if args.dry_run and summary_file is None:
        summary_file = DEFAULT_DRYRUN_SUMMARY

    try:
        cfg = load_config(require_secrets=not args.dry_run)
    except ConfigError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    # Dry-run (local file) is always a single cycle. Live runs loop per config,
    # unless --once / --loop override it.
    looping = (not args.dry_run) and (args.loop or (cfg.one_shot is False and not args.once))

    if looping:
        # The loop is self-alerting (banner+bell on new data, heartbeat otherwise)
        # and swallows recoverable per-cycle errors, so just run it.
        cycles = run_loop(
            cfg, once=False, state_dir=args.state_dir,
            no_tricaster=args.no_tricaster, random_votes=args.random,
        )
        log.info("run_loop completed after %d cycle(s).", cycles)
        return 0

    try:
        result = run_once(
            cfg, summary_file=summary_file, state_dir=args.state_dir,
            no_tricaster=args.no_tricaster, random_votes=args.random,
        )
    except ingest.HoldError as exc:
        print(f"HOLD: {exc}")
        return 0
    except (ingest.IngestError, schema.SchemaError, RetrieveError, DeliveryError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    # Same two-tier alert as the loop: prominent banner + bell on new data, quiet
    # heartbeat otherwise - so a single cycle signals just like a loop cycle.
    if result.is_new:
        alerts.announce_new_data(result, cycle=1)
    else:
        alerts.announce_heartbeat(result, cycle=1)
    print(format_report(result, dry_run=args.dry_run))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
