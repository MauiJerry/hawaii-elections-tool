"""
---
name: datalink
description: Write the Tricaster DataLink CSV from Contest/Candidate models - output FORMAT only, no key mapping.
version: 0.1
date: 2026-07-16
---

Emits the row format the NewTek Tricaster DataLink reads on air. Ported from the
2024 JI_Code datalink.write_datalink, converted to dataclass inputs + pathlib.

SCOPE - format only. This module renders whatever ``datalink_id`` strings the
models already carry; it does NOT decide those strings. The State-summary-ID ->
%key% mapping (ContestKey / CandidateKey) is a separate, still-BLOCKED stage
(see data/README.md - waiting on Akaku's 2026 Tricaster templates). Keeping the
writer independent of the mapping is what lets us build and test it now: a
single wrong key string silently breaks a graphic (the 2024 key-drift failure),
so the strings stay unasserted until Akaku confirms them.

Row format (one contest group), matching data/datalink_sample.2026-primary.csv:

    <ContestID>,<Contest display value>
    <ContestID>-blankover-COUNT,<n>,<ContestID>-blankover-PCT,<p>%
    <ContestID>-candidate-NN,<Name>,<...>-candidate-NN-VOTE,<n>,<...>-candidate-NN-PCT,<p>%

The 2026 "candidate-NN" dash and the party-split contest IDs come entirely from
the models' datalink_id values, not from this writer.

Two deliberate deviations from the emailed sample, both flagged for Akaku:
  1. Blank separator lines between contest groups are NOT emitted (cosmetic in
     the sample; the 2024 on-air writer did not emit them).
  2. The federal / national roll-up block (US House/Senate totals, national
     President) is NOT written here - that is a separate manual-entry stage.
  3. RESOLVED (broadcaster, option a): the Wailuku council title originally carried
     internal commas ("County Council - Wailuku, Waihee, Waikapu"). The broadcaster
     chose to drop them, so the title is now comma-free in maui_contest_ids.csv and no
     2026 contest title contains a comma. csv.writer therefore never has to quote
     a display value on air. If a future title reintroduces a comma, revisit
     whether the Tricaster accepts RFC-4180-quoted values before trusting it.
"""

from __future__ import annotations

import csv
import logging
from collections import defaultdict
from pathlib import Path
from typing import Sequence

from .models import Candidate, Contest

log = logging.getLogger(__name__)


def _pct(value: float | int | str) -> str:
    """Render a percent value with a trailing '%', matching the sample."""
    return f"{value}%"


def build_rows(
    contests: Sequence[Contest],
    candidates: Sequence[Candidate],
) -> list[list[object]]:
    """Build the DataLink rows for the given contests and candidates.

    Contests are emitted in the order given. Within each contest, candidates
    are emitted in the order they appear in ``candidates`` (filtered to that
    contest). Separated from file writing so the format can be asserted without
    touching disk.

    Args:
        contests: Contests of interest, each carrying its datalink_id/value and
            running blank+overvote tallies.
        candidates: Candidates of interest, each carrying its datalink_id/value
            and running vote tallies. Grouped onto contests by contest_id.

    Returns:
        A list of rows (each a list of field values) ready for csv.writer.
    """
    by_contest: dict[str, list[Candidate]] = defaultdict(list)
    for cand in candidates:
        by_contest[cand.contest_id].append(cand)

    rows: list[list[object]] = []
    for contest in contests:
        cid = contest.datalink_id
        rows.append([cid, contest.datalink_value])
        rows.append(
            [
                f"{cid}-blankover-COUNT",
                contest.bad_boi,
                f"{cid}-blankover-PCT",
                _pct(contest.percent_bad_boi),
            ]
        )
        for cand in by_contest.get(contest.contest_id, []):
            did = cand.datalink_id
            rows.append(
                [
                    did,
                    cand.datalink_value,
                    f"{did}-VOTE",
                    cand.total_votes,
                    f"{did}-PCT",
                    _pct(cand.percent_votes),
                ]
            )
    return rows


def write_datalink(
    contests: Sequence[Contest],
    candidates: Sequence[Candidate],
    out_path: Path,
) -> Path:
    """Write the DataLink CSV for the given contests/candidates.

    Args:
        contests: Contests of interest (see build_rows).
        candidates: Candidates of interest (see build_rows).
        out_path: Destination CSV path. Parent directories are created.

    Returns:
        The path written.

    Raises:
        OSError: If the file cannot be written.
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rows = build_rows(contests, candidates)
    with out_path.open("w", newline="", encoding="utf-8") as csvfile:
        writer = csv.writer(csvfile)
        writer.writerows(rows)
    log.info("DataLink file written to %s (%d rows)", out_path, len(rows))
    return out_path
