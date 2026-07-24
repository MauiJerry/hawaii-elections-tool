"""
---
name: mapping
description: Build Contest/Candidate models from filtered summary rows + the contest/candidate key files.
version: 0.1
date: 2026-07-16
---

The "map" stage between the parsed State summary and the DataLink writer. Given
the Maui-filtered rows, the contest selection (Contest ID -> Tricaster contest
key + display), and the CandidateKey (Contest ID + Candidate ID -> Tricaster
candidate key + display), it produces the Contest/Candidate models the writer
serializes.

Tally + percent math replicates the 2024 tool exactly (JI_Code results.py):
  bad_boi        = blank + over + invalid       (each = mail + in-person)
  contest total  = sum(candidate total votes) + bad_boi
  percent        = value / contest total * 100, rounded to 1 dp, 0 when total 0
"""

from __future__ import annotations

import csv
import logging
from collections import defaultdict
from pathlib import Path

from .models import Candidate, Contest
from .selection import MauiContest

log = logging.getLogger(__name__)

CONTEST_ID = "#Contest ID"      # summary-row column: the contest identifier
CANDIDATE_ID = "Candidate ID"   # summary-row column: candidate id (unique within a contest)

# Required columns of the CandidateKey CSV (Contest+Candidate ID -> Tricaster key).
_CAND_KEY_COLUMNS = ("#Contest ID", "Candidate ID", "DataLinkID", "DataLinkValue")


class MappingError(RuntimeError):
    """Raised when the CandidateKey file is missing or malformed."""


def _to_int(value: str | None) -> int:
    try:
        return int((value or "").strip() or 0)
    except ValueError:
        return 0


def _pct(value: int, total: int) -> float:
    """Percent of total, 1 dp, 0 when total is 0 (2024 results.py semantics)."""
    return round(value / total * 100, 1) if total > 0 else 0.0


def load_candidate_key(path: Path) -> dict[tuple[str, str], tuple[str, str]]:
    """Load the CandidateKey mapping.

    Args:
        path: Path to CandidateKey.csv.

    Returns:
        (Contest ID, Candidate ID) -> (DataLinkID, DataLinkValue).

    Raises:
        MappingError: If the file is missing, lacks required columns, or has a
            duplicate (Contest ID, Candidate ID). Fail loud - a bad candidate
            key silently mis-labels or drops an on-air result.
    """
    path = Path(path)
    if not path.is_file():
        raise MappingError(f"CandidateKey not found: {path}")

    mapping: dict[tuple[str, str], tuple[str, str]] = {}
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        header = tuple(reader.fieldnames or ())
        missing = [c for c in _CAND_KEY_COLUMNS if c not in header]
        if missing:
            raise MappingError(f"{path} missing columns: {missing} (has {list(header)})")
        for line_no, row in enumerate(reader, start=2):
            key = ((row["#Contest ID"] or "").strip(), (row["Candidate ID"] or "").strip())
            if not key[0] or not key[1]:
                raise MappingError(f"{path}:{line_no} empty Contest/Candidate ID")
            if key in mapping:
                raise MappingError(f"{path}:{line_no} duplicate mapping for {key}")
            mapping[key] = (
                (row["DataLinkID"] or "").strip(),
                (row["DataLinkValue"] or "").strip(),
            )
    if not mapping:
        raise MappingError(f"{path} contains no candidate mappings")
    log.info("Loaded %d candidate mappings from %s", len(mapping), path)
    return mapping


def build_models(
    rows: list[dict[str, str]],
    selection: dict[str, MauiContest],
    candidate_key: dict[tuple[str, str], tuple[str, str]],
) -> tuple[list[Contest], list[Candidate], list[str]]:
    """Build Contest/Candidate models from Maui-filtered rows.

    Args:
        rows: Maui-filtered summary rows (one per candidate).
        selection: Contest ID -> MauiContest (contest-level DataLink mapping).
        candidate_key: (Contest ID, Candidate ID) -> (DataLinkID, DataLinkValue).

    Returns:
        (contests, candidates, unmapped) where contests/candidates are ordered
        by the selection order then candidate DataLink key, and unmapped is a
        list of "Contest/Candidate name" strings for rows with no CandidateKey
        entry (surfaced, not fatal - their Tricaster slot stays unfilled).
    """
    rows_by_contest: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        rows_by_contest[(row.get(CONTEST_ID) or "").strip()].append(row)

    contests: list[Contest] = []
    candidates: list[Candidate] = []
    unmapped: list[str] = []

    for cid, mc in selection.items():
        crows = rows_by_contest.get(cid)
        if not crows:
            continue  # absent from feed; reported via selection.missing_ids
        head = crows[0]
        blank = _to_int(head["Mail Blank Votes"]) + _to_int(head["In-Person Blank Votes"])
        over = _to_int(head["Mail Over Votes"]) + _to_int(head["In-Person Over Votes"])
        invalid = _to_int(head["Mail Invalid Votes"]) + _to_int(head["In-Person Invalid Votes"])
        bad_boi = blank + over + invalid
        cand_total = sum(_to_int(r["Total Votes"]) for r in crows)
        contest_total = cand_total + bad_boi

        contests.append(
            Contest(
                contest_id=cid,
                contest_title=mc.contest_title,
                contest_type="",
                contest_seq_nbr="",
                num_candidates=len(crows),
                datalink_id=mc.datalink_key,
                datalink_value=mc.datalink_value,
                contest_party=mc.contest_party,
                total_votes=contest_total,
                blank=blank,
                over=over,
                invalid=invalid,
                bad_boi=bad_boi,
                percent_bad_boi=_pct(bad_boi, contest_total),
            )
        )

        contest_cands: list[Candidate] = []
        for row in crows:
            cand_id = (row.get(CANDIDATE_ID) or "").strip()
            mapped = candidate_key.get((cid, cand_id))
            if mapped is None:
                unmapped.append(f"{cid}/{cand_id} {row.get('Candidate Name', '')}")
                continue
            datalink_id, datalink_value = mapped
            votes = _to_int(row["Total Votes"])
            contest_cands.append(
                Candidate(
                    contest_id=cid,
                    candidate_id=cand_id,
                    candidate_name=row.get("Candidate Name", ""),
                    datalink_id=datalink_id,
                    datalink_value=datalink_value,
                    contest_title=mc.contest_title,
                    contest_party=mc.contest_party,
                    mail_votes=_to_int(row.get("Mail Votes")),
                    in_person_votes=_to_int(row.get("In-Person Votes")),
                    total_votes=votes,
                    percent_votes=_pct(votes, contest_total),
                )
            )
        # Deterministic on-air order: by candidate DataLink key (zero-padded NN).
        contest_cands.sort(key=lambda c: c.datalink_id)
        candidates.extend(contest_cands)

    if unmapped:
        log.warning("%d candidate rows have no CandidateKey mapping: %s",
                    len(unmapped), "; ".join(unmapped))
    return contests, candidates, unmapped
