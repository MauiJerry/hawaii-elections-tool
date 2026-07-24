"""
---
name: detect
description: Content-based "is this actually new?" detector - compares parsed results, not the file's Last-Modified.
version: 0.1
date: 2026-07-09
---

The #1 unsolved 2024 problem: the State server's file timestamp changed every
10-20 minutes even when the numbers were identical, so the tool re-processed and
re-printed a full document every cycle. See LessonsLearned_2022_2024.md.

Fix: decide "new" from the parsed data itself. We compute a stable signature
over the vote-bearing rows that is independent of row order and of any
whitespace/formatting noise. Identical numbers -> identical signature -> not new.

The signature is persisted to a small state file between polls so a restart does
not force a re-print.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

from .schema import EXPECTED_SUMMARY_COLUMNS

log = logging.getLogger(__name__)


def results_signature(
    rows: list[dict[str, str]],
    columns: tuple[str, ...] = EXPECTED_SUMMARY_COLUMNS,
) -> str:
    """Compute an order-independent SHA-256 signature of the parsed results.

    Each row is reduced to its (column, stripped-value) pairs in a fixed column
    order; the rows are then sorted so that a reordered-but-identical file yields
    the same signature. Any real change to votes, precincts, or candidates
    changes the signature.

    Args:
        rows: Parsed summary rows (dicts keyed by column name).
        columns: Columns to include in the signature, in canonical order.

    Returns:
        A hex SHA-256 digest.
    """
    canonical = sorted(
        [(col, (row.get(col) or "").strip()) for col in columns] for row in rows
    )
    blob = json.dumps(canonical, ensure_ascii=True)
    return hashlib.sha256(blob.encode("ascii")).hexdigest()


def evaluate(
    rows: list[dict[str, str]], previous_signature: str | None
) -> tuple[bool, str]:
    """Return (is_new, new_signature) for the given rows.

    Args:
        rows: Newly parsed summary rows.
        previous_signature: Signature of the last processed data, or None if
            nothing has been processed yet (in which case it is always new).

    Returns:
        (is_new, signature): is_new is False only when the signature exactly
        matches previous_signature.
    """
    signature = results_signature(rows)
    is_new = signature != previous_signature
    log.info(
        "Detector: %s (sig %s...)",
        "NEW data" if is_new else "no change",
        signature[:12],
    )
    return is_new, signature


def load_signature(path: Path) -> str | None:
    """Read a persisted signature, or None if the state file does not exist."""
    path = Path(path)
    if not path.is_file():
        return None
    value = path.read_text(encoding="ascii").strip()
    return value or None


def save_signature(path: Path, signature: str) -> None:
    """Persist a signature to the state file (creating parent dirs)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(signature, encoding="ascii")
