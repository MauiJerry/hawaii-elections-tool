"""
---
name: schema
description: Fail-loud schema validation for the Hawaii State summary text file, plus primary-vs-general detection.
version: 0.1
date: 2026-07-09
---

The State "Statewide Summary" text file is a CSV with one row per candidate;
contest-level fields repeat on every row of that contest.

This module is the milestone centerpiece: validate the incoming columns against
the known schema and FAIL LOUD on drift, rather than silently mis-parsing. It
also classifies the file as a primary (party-segmented) or general election,
because the two carry different data shapes (see LessonsLearned_2022_2024.md).
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

# Exact column order of the stripped State summary header, confirmed from the
# 2024 archive (download/*.striped.txt). The line begins with "#Contest ID".
EXPECTED_SUMMARY_COLUMNS: tuple[str, ...] = (
    "#Contest ID",
    "Contest Title",
    "Contest Seq Nbr",
    "Contest Type",
    "Contest Party",
    "Mail Blank Votes",
    "In-Person Blank Votes",
    "Mail Over Votes",
    "In-Person Over Votes",
    "Mail Invalid Votes",
    "In-Person Invalid Votes",
    "Registered Voters",
    "Total Precincts",
    "Counted Precincts",
    "Candidate ID",
    "Candidate Name",
    "Candidate Seq Nbr",
    "Candidate Party",
    "Mail Votes",
    "In-Person Votes",
    "Total Votes",
)

# The header row that marks the start of real data.
DATA_HEADER_PREFIX = "#Contest ID"
# First-line format marker of the 2026 State files ("#FormatVersion 1"). The
# tool targets the 2026 format only; anything else fails loud in ingest.
FORMAT_MARKER_PREFIX = "#FormatVersion"
# Delimiter of the 2026 files (tab-separated).
SUMMARY_DELIMITER = "\t"
# Placeholder the State posts before real results exist.
HOLD_MARKER = "Information will be posted at a later date."


class SchemaError(ValueError):
    """Raised when the incoming summary columns do not match the known schema."""


def validate_summary_columns(fieldnames: list[str] | None) -> None:
    """Validate parsed CSV header against EXPECTED_SUMMARY_COLUMNS.

    Args:
        fieldnames: Column names as read by csv.DictReader (order preserved).

    Raises:
        SchemaError: If fieldnames is empty, or columns are missing, extra, or
            reordered relative to the known schema. Fail loud - do not attempt
            to parse a drifted file.
    """
    if not fieldnames:
        raise SchemaError("Summary file has no header row (fieldnames empty).")

    got = tuple(name.strip() for name in fieldnames)
    if got == EXPECTED_SUMMARY_COLUMNS:
        return

    expected_set = set(EXPECTED_SUMMARY_COLUMNS)
    got_set = set(got)
    missing = [c for c in EXPECTED_SUMMARY_COLUMNS if c not in got_set]
    extra = [c for c in got if c not in expected_set]

    detail = []
    if missing:
        detail.append(f"missing columns: {missing}")
    if extra:
        detail.append(f"unexpected columns: {extra}")
    if not missing and not extra:
        detail.append(
            "same columns but different order:\n"
            f"  expected: {EXPECTED_SUMMARY_COLUMNS}\n"
            f"  got:      {got}"
        )
    raise SchemaError(
        "State summary schema drift detected - refusing to parse. "
        + "; ".join(detail)
    )


def detect_election_type(rows: list[dict[str, str]]) -> str:
    """Classify a parsed summary as 'primary' or 'general'.

    The primary is party-segmented: the 'Contest Party' column is populated
    (e.g. 'G', 'R', 'D') and the same office appears under multiple Contest IDs,
    one per party. The general leaves 'Contest Party' blank.

    Args:
        rows: Parsed data rows (each a dict keyed by column name).

    Returns:
        'primary' if any row carries a non-empty Contest Party, else 'general'.

    Raises:
        SchemaError: If rows is empty (nothing to classify).
    """
    if not rows:
        raise SchemaError("Cannot classify election type: no data rows.")

    has_party = any((row.get("Contest Party") or "").strip() for row in rows)
    election_type = "primary" if has_party else "general"
    log.info("Detected election type: %s", election_type)
    return election_type


def assert_election_type_matches(detected: str, configured: str) -> None:
    """Fail loud if the detected election type contradicts config.

    Guards against pointing the tool at the wrong feed (e.g. running with
    ELECTION_TYPE=primary against a general file), which would silently produce
    wrong graphics.

    Raises:
        SchemaError: If detected != configured.
    """
    if detected != configured:
        raise SchemaError(
            f"Election-type mismatch: config says '{configured}' but the "
            f"downloaded file looks like '{detected}'. Refusing to proceed."
        )
