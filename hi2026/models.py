"""
---
name: models
description: Dataclasses for contests and candidates - the structured data passed between modules.
version: 0.1
date: 2026-07-09
---

Ported from the 2024 contests.py / candidates.py classes, converted to
dataclasses. A Contest/Candidate carries both its key-file mapping (which
contest we show, its on-air DataLink id/value) and the live tallies loaded
from a State summary file.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Contest:
    """A contest of interest and its running tallies.

    Identity is (contest_id). For the primary, contest_id is party-specific -
    the same office appears under a different id per party.
    """

    contest_id: str
    contest_title: str
    contest_type: str
    contest_seq_nbr: str
    num_candidates: int
    datalink_id: str
    datalink_value: str
    contest_party: str = ""
    # Running tallies (populated from the summary file).
    total_votes: int = 0
    blank: int = 0
    over: int = 0
    invalid: int = 0
    bad_boi: int = 0
    percent_bad_boi: float = 0.0

    def __post_init__(self) -> None:
        # Contest ID must stay a string - leading zeros and string joins depend
        # on it (see LessonsLearned: key spellings must match Tricaster exactly).
        self.contest_id = str(self.contest_id)


@dataclass
class Candidate:
    """A candidate of interest and its running tallies.

    Identity is the composite key "contest_id candidate_id" (``index``), because
    candidate_id is only unique within a contest.
    """

    contest_id: str
    candidate_id: str
    candidate_name: str
    datalink_id: str
    datalink_value: str
    contest_title: str
    contest_party: str = ""
    mail_votes: int = 0
    in_person_votes: int = 0
    total_votes: int = 0
    percent_votes: float = 0.0
    index: str = field(init=False)

    def __post_init__(self) -> None:
        self.contest_id = str(self.contest_id)
        self.candidate_id = str(self.candidate_id)
        self.index = f"{self.contest_id} {self.candidate_id}"
