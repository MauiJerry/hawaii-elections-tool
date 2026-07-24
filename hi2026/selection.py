"""
---
name: selection
description: Load the Maui contest-of-interest list and filter a State summary down to those contests.
version: 0.1
date: 2026-07-16
---

Akaku's broadcast covers only the Maui + statewide races, not the full 135-contest
State feed. This module loads data/maui_contest_ids.csv - the 31 Contest IDs
the broadcaster's Tricaster DataLink covers - and filters the parsed summary rows
to just those contests.

Selection is by **Contest ID**, never by Title: the State feed lists the Maui
and Kauai mayoral races under the identical title "Mayor" with no county column,
so only the numeric Contest ID (Maui = 568, Kauai = 374) separates them.

The file also carries each contest's DataLink Key + Value (the broadcaster's
authoritative Tricaster %key% / on-air display), so it doubles as the contest half of the
key mapping. The per-candidate key mapping (CandidateKey) remains separate.
"""

from __future__ import annotations

import csv
import logging
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

CONTEST_ID_COLUMN = "#Contest ID"  # summary-row column used to match the selection

# Columns the maui_contest_ids.csv selection file must contain.
_REQUIRED_COLUMNS = (
    "Contest ID",
    "Contest Party",
    "Contest Title",
    "DataLink Key",
    "DataLink Value",
)


class SelectionError(RuntimeError):
    """Raised when the Maui contest selection is missing, malformed, or unusable."""


@dataclass(frozen=True)
class MauiContest:
    """One Maui contest of interest and its Tricaster DataLink mapping."""

    contest_id: str
    contest_party: str
    contest_title: str
    datalink_key: str
    datalink_value: str


def load_selection(path: Path) -> dict[str, MauiContest]:
    """Load the Maui contest selection, keyed by State Contest ID.

    Args:
        path: Path to maui_contest_ids.csv.

    Returns:
        Mapping of Contest ID -> MauiContest, in file order (broadcast order).

    Raises:
        SelectionError: If the file is missing, has the wrong columns, is empty,
            or contains duplicate Contest IDs. Fail loud - a broken selection
            would silently drop or double-count contests on air.
    """
    path = Path(path)
    if not path.is_file():
        raise SelectionError(f"Maui contest selection not found: {path}")

    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        header = tuple(reader.fieldnames or ())
        missing_cols = [c for c in _REQUIRED_COLUMNS if c not in header]
        if missing_cols:
            raise SelectionError(
                f"{path} missing required columns: {missing_cols} (has {list(header)})"
            )

        selection: dict[str, MauiContest] = {}
        for line_no, row in enumerate(reader, start=2):
            contest_id = (row["Contest ID"] or "").strip()
            if not contest_id:
                raise SelectionError(f"{path}:{line_no} has an empty Contest ID")
            if contest_id in selection:
                raise SelectionError(
                    f"{path}:{line_no} duplicate Contest ID {contest_id!r}"
                )
            selection[contest_id] = MauiContest(
                contest_id=contest_id,
                contest_party=(row["Contest Party"] or "").strip(),
                contest_title=(row["Contest Title"] or "").strip(),
                datalink_key=(row["DataLink Key"] or "").strip(),
                datalink_value=(row["DataLink Value"] or "").strip(),
            )

    if not selection:
        raise SelectionError(f"{path} contains no contests")
    log.info("Loaded %d Maui contests from %s", len(selection), path)
    return selection


def filter_to_selection(
    rows: list[dict[str, str]],
    selection: dict[str, MauiContest],
) -> tuple[list[dict[str, str]], list[str]]:
    """Filter summary rows to the selected Maui contests.

    Args:
        rows: Parsed summary rows (each a dict keyed by summary column name).
        selection: Contest-ID -> MauiContest mapping from load_selection.

    Returns:
        (kept_rows, missing_ids) where kept_rows are the rows whose Contest ID
        is in the selection, and missing_ids are selected Contest IDs that do
        not appear in the feed at all (in selection order).

    Raises:
        SelectionError: If NONE of the selected contests appear in the feed -
            that indicates the wrong summary or the wrong selection file, which
            must fail loud rather than silently produce an empty broadcast.
    """
    present: set[str] = set()
    kept: list[dict[str, str]] = []
    for row in rows:
        cid = (row.get(CONTEST_ID_COLUMN) or "").strip()
        if cid in selection:
            kept.append(row)
            present.add(cid)

    missing_ids = [cid for cid in selection if cid not in present]

    if not present:
        raise SelectionError(
            f"None of the {len(selection)} selected Maui contests appear in the "
            "feed - wrong summary file or wrong selection list."
        )
    if missing_ids:
        log.warning(
            "%d selected Maui contests absent from feed: %s",
            len(missing_ids),
            ", ".join(missing_ids),
        )
    return kept, missing_ids
