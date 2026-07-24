"""
---
name: ingest_pdf
description: Fallback ingest - parse the State media-results SUMMARY PDF and overlay its real votes onto the summary.txt roster rows.
version: 0.1
date: 2026-07-22
dependencies: pymupdf>=1.24
---

Why this exists: on 2026-07-22 the State's summary.txt feed was confirmed
all-zero during the test window while the media-site SUMMARY PDF (com.pdf /
histatewide.pdf) carried real vote numbers. The State updates the PDF but not
the txt, and may do the same on election night. This module is the fallback:
it reads the PDF, then OVERLAYS its vote counts onto the roster rows produced by
ingest.read_summary_* so the rest of the pipeline (selection -> mapping ->
datalink -> report -> charts) runs unchanged.

Join strategy - candidate NAME SET, not title:
    The PDF and the txt use identical candidate/contest name spellings, but the
    PDF's CONTEST titles differ ("Mayor, County of Maui" vs roster "Mayor";
    multi-seat councils insert a "Number To Vote For: N" sub-line). So contests
    are matched to a roster Contest ID by their set of candidate names, which is
    unique per contest and title-independent. Candidate votes are then matched
    within the contest by name.

The PDF text (PyMuPDF get_text) is a flat line stream. Each result is a label
followed by a value that is EITHER two lines ("42" then "79.2%") OR one combined
line ("18 100.0%"); both forms occur and are handled. A "REGISTRATION AND
TURNOUT" section ends the contest-results region.
"""

from __future__ import annotations

import csv
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

# --- line classification ---------------------------------------------------
INT_RE = re.compile(r"^-?[\d,]+$")
PCT_RE = re.compile(r"^\d+(?:\.\d+)?%$")
COMBO_RE = re.compile(r"^(-?[\d,]+)\s+\d+(?:\.\d+)?%$")
# Partisan contest header suffix: "<title> - <PARTY>" (party = 1-3 uppercase).
CONTEST_PARTY_RE = re.compile(r"^(.*\S)\s-\s([A-Z]{1,3})$")

TURNOUT_MARKER = "REGISTRATION AND TURNOUT"
# Lines that are page furniture or sub-headers, never a contest header.
SKIP_PREFIXES = (
    "PRIMARY ELECTION",
    "GENERAL ELECTION",
    "SUMMARY REPORT",
    "Run ",
    "Page ",
    "Printed on:",
    "Number To Vote For",
    "TOTAL",
    "(",  # legend line "(D) - DEMOCRATIC PARTY (D) ..."
    "*",  # "*****" section separators
)

# Roster column names (2026 summary schema).
_CONTEST_ID = "#Contest ID"        # roster column: contest identifier
_CANDIDATE_NAME = "Candidate Name"  # roster column: candidate name (the join key)


class PdfIngestError(RuntimeError):
    """Raised when the PDF cannot be read or yields no parseable contests."""


@dataclass
class PdfContest:
    """One contest parsed from the PDF (pre-join, title as printed)."""

    raw_title: str
    party: str
    candidates: list[tuple[str, int]] = field(default_factory=list)
    blank: int = 0
    over: int = 0


@dataclass
class OverlayResult:
    """Outcome of overlaying PDF votes onto roster rows."""

    rows: list[dict[str, str]]
    matched_contest_ids: list[str]
    unmatched_pdf_contests: list[str]
    nonzero_candidate_rows: int


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip())


def _value_at(lines: list[str], i: int) -> tuple[int, int] | None:
    """If a vote value starts at line i, return (votes, lines_consumed) else None.

    Handles both the two-line form ("42" / "79.2%") and the one-line combined
    form ("18 100.0%").
    """
    n = len(lines)
    if i >= n:
        return None
    m = COMBO_RE.match(lines[i])
    if m:
        return int(m.group(1).replace(",", "")), 1
    if i + 1 < n and INT_RE.match(lines[i]) and PCT_RE.match(lines[i + 1]):
        return int(lines[i].replace(",", "")), 2
    return None


def _is_value_line(s: str) -> bool:
    return bool(COMBO_RE.match(s) or INT_RE.match(s) or PCT_RE.match(s))


def extract_lines(source: Path | str | bytes) -> list[str]:
    """Return the PDF's non-empty text lines in reading order.

    Args:
        source: A path to a PDF file, or the raw PDF bytes (so a downloaded PDF
            can be parsed without touching disk).

    Raises:
        PdfIngestError: If the file is missing or PyMuPDF cannot open it.
    """
    try:
        import fitz  # PyMuPDF; lazy import so non-PDF runs need no dep.
    except ImportError as exc:  # pragma: no cover - env-specific
        raise PdfIngestError(
            "PyMuPDF (pymupdf) is required to parse the results PDF."
        ) from exc
    try:
        if isinstance(source, (bytes, bytearray)):
            doc = fitz.open(stream=bytes(source), filetype="pdf")
        else:
            pdf_path = Path(source)
            if not pdf_path.is_file():
                raise PdfIngestError(f"PDF not found: {pdf_path}")
            doc = fitz.open(pdf_path)
    except PdfIngestError:
        raise
    except Exception as exc:  # noqa: BLE001 - surface any fitz failure as ours
        raise PdfIngestError(f"Cannot open PDF: {exc}") from exc
    lines: list[str] = []
    for page in doc:
        lines.extend(page.get_text().splitlines())
    return [ln.strip() for ln in lines if ln.strip()]


def parse_pdf_contests(lines: list[str]) -> list[PdfContest]:
    """Parse the PDF line stream into contests with candidate vote tallies.

    A contest header is a non-junk, non-value line that is NOT immediately
    followed by a vote value (its next line is the first candidate label). A
    result entry is a label immediately followed by a vote value. Parsing stops
    at the REGISTRATION AND TURNOUT section.
    """
    contests: list[PdfContest] = []
    cur: PdfContest | None = None
    i, n = 0, len(lines)
    while i < n:
        s = lines[i]
        if s.startswith(TURNOUT_MARKER):
            break
        if any(s.startswith(p) for p in SKIP_PREFIXES) or _is_value_line(s):
            i += 1
            continue
        value = _value_at(lines, i + 1)
        if value is not None:
            votes, consumed = value
            label = _norm(s)
            low = label.lower()
            if low.startswith("blank votes"):
                if cur is not None:
                    cur.blank = votes
            elif low.startswith("over votes"):
                if cur is not None:
                    cur.over = votes
            elif cur is not None:
                cur.candidates.append((label, votes))
            i += 1 + consumed
            continue
        # Not an entry -> contest header.
        m = CONTEST_PARTY_RE.match(s)
        party = m.group(2) if m else ""
        cur = PdfContest(raw_title=_norm(s), party=party)
        contests.append(cur)
        i += 1
    return [c for c in contests if c.candidates]


def _build_roster_index(rows: list[dict[str, str]]):
    """Return (names_by_cid, cid_by_nameset).

    names_by_cid: cid -> frozenset(normalized candidate names)
    cid_by_nameset: frozenset(names) -> cid, only for sets unique to one cid
    """
    names: dict[str, set[str]] = {}
    for row in rows:
        cid = (row.get(_CONTEST_ID) or "").strip()
        names.setdefault(cid, set()).add(_norm(row.get(_CANDIDATE_NAME, "")))
    names_by_cid = {cid: frozenset(s) for cid, s in names.items()}
    nameset_to_cids: dict[frozenset[str], list[str]] = {}
    for cid, s in names_by_cid.items():
        nameset_to_cids.setdefault(s, []).append(cid)
    cid_by_nameset = {
        s: cids[0] for s, cids in nameset_to_cids.items() if len(cids) == 1
    }
    return names_by_cid, cid_by_nameset


def _match_contest(pdf: PdfContest, names_by_cid, cid_by_nameset) -> str | None:
    """Resolve a PdfContest to a roster Contest ID by candidate name set.

    Exact set match first; else the unique roster contest whose candidate set
    contains all of the PDF contest's candidate names.
    """
    pdf_names = frozenset(_norm(name) for name, _ in pdf.candidates)
    cid = cid_by_nameset.get(pdf_names)
    if cid is not None:
        return cid
    supersets = [
        cid for cid, roster_names in names_by_cid.items()
        if pdf_names and pdf_names <= roster_names
    ]
    return supersets[0] if len(supersets) == 1 else None


def overlay_pdf_votes(
    rows: list[dict[str, str]], pdf: Path | str | bytes
) -> OverlayResult:
    """Overlay PDF vote counts onto roster rows, matched by candidate name set.

    Args:
        rows: Roster rows from ingest.read_summary_* (structure + zero votes).
        pdf: Path to, or raw bytes of, the media-results SUMMARY PDF with votes.

    Returns:
        OverlayResult with the mutated rows plus a match report. Rows for
        contests present in the PDF get their per-candidate ``Total Votes`` and
        contest ``Mail Blank Votes`` / ``Mail Over Votes`` set from the PDF (the
        In-Person and Invalid columns are zeroed so mapping's mail+in-person
        sums are not double-counted).

    Raises:
        PdfIngestError: If the PDF yields no parseable contests.
    """
    pdf_contests = parse_pdf_contests(extract_lines(pdf))
    if not pdf_contests:
        raise PdfIngestError("No parseable contests in PDF.")

    names_by_cid, cid_by_nameset = _build_roster_index(rows)
    rows_by_cid: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        rows_by_cid.setdefault((row.get(_CONTEST_ID) or "").strip(), []).append(row)

    matched: list[str] = []
    unmatched: list[str] = []
    nonzero = 0

    for pc in pdf_contests:
        cid = _match_contest(pc, names_by_cid, cid_by_nameset)
        if cid is None:
            unmatched.append(f"{pc.raw_title} [{pc.party}]")
            continue
        matched.append(cid)
        votes_by_name = {_norm(name): v for name, v in pc.candidates}
        crows = rows_by_cid.get(cid, [])
        for row in crows:
            name = _norm(row.get(_CANDIDATE_NAME, ""))
            v = votes_by_name.get(name)
            if v is not None:
                row["Total Votes"] = str(v)
                if v:
                    nonzero += 1
            # Contest-level blank/over live on every row; mapping reads row[0].
            row["Mail Blank Votes"] = str(pc.blank)
            row["In-Person Blank Votes"] = "0"
            row["Mail Over Votes"] = str(pc.over)
            row["In-Person Over Votes"] = "0"
            row["Mail Invalid Votes"] = "0"
            row["In-Person Invalid Votes"] = "0"

    log.info(
        "PDF overlay: %d PDF contests, %d matched, %d unmatched, %d nonzero cand rows",
        len(pdf_contests), len(matched), len(unmatched), nonzero,
    )
    return OverlayResult(
        rows=rows,
        matched_contest_ids=matched,
        unmatched_pdf_contests=unmatched,
        nonzero_candidate_rows=nonzero,
    )


# Header of the flat PDF-to-CSV export (write_pdf_csv).
CSV_COLUMNS = ("Contest Title", "Party", "Entry Type", "Name", "Votes", "Percent")


def write_pdf_csv(pdf_path: Path, out_csv: Path) -> int:
    """Convert a results PDF straight to a flat CSV (one row per candidate).

    Faithful dump of what the PDF prints - contest title exactly as shown, each
    candidate's vote count, plus the contest's Blank Votes / Over Votes rows.
    Percent is recomputed as votes / contest_total * 100 (contest_total = sum of
    candidate votes + blank + over), matching the tool's tally math.

    Args:
        pdf_path: Source results PDF.
        out_csv: Destination CSV path (parent created if absent).

    Returns:
        Number of contests written.

    Raises:
        PdfIngestError: If the PDF yields no parseable contests.
    """
    contests = parse_pdf_contests(extract_lines(pdf_path))
    if not contests:
        raise PdfIngestError(f"No parseable contests in PDF: {pdf_path}")

    out_csv = Path(out_csv)
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_COLUMNS)
        for c in contests:
            # Strip the " - PARTY" suffix from the title; party has its own column.
            title = c.raw_title
            if c.party and title.endswith(f" - {c.party}"):
                title = title[: -len(f" - {c.party}")]
            total = sum(v for _n, v in c.candidates) + c.blank + c.over
            pct = (lambda v: round(v / total * 100, 1) if total > 0 else 0.0)
            for name, votes in c.candidates:
                writer.writerow(
                    [title, c.party, "Candidate", name, votes, pct(votes)]
                )
            writer.writerow([title, c.party, "Blank", "Blank Votes",
                             c.blank, pct(c.blank)])
            writer.writerow([title, c.party, "Over", "Over Votes",
                             c.over, pct(c.over)])
    log.info("Wrote %d contests to %s", len(contests), out_csv)
    return len(contests)


def write_full_summary_csv(
    pdf_path: Path, roster_path: Path, out_csv: Path
) -> int:
    """Write the FULL 21-column State summary schema as CSV, PDF votes overlaid.

    The PDF alone lacks Contest ID / Candidate ID / seq / etc.; those come from
    the roster (a served summary.txt, which carries full structure even when its
    own vote columns are zero). This joins the two: roster structure + real PDF
    Total Votes and Blank/Over. Columns the PDF cannot supply - the mail-vs-in-
    person split, Invalid votes, Registered Voters, precinct counts - stay as the
    roster has them (currently zero), because no populated source exists.

    Args:
        pdf_path: Results PDF with real votes.
        roster_path: A summary.txt (structure + IDs; votes may be zero).
        out_csv: Destination CSV path.

    Returns:
        Number of candidate rows written.

    Raises:
        PdfIngestError: If the PDF yields no parseable contests.
    """
    from . import ingest, schema

    _fieldnames, rows = ingest.read_summary_file(roster_path)
    overlay_pdf_votes(rows, pdf_path)  # mutates rows in place

    out_csv = Path(out_csv)
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    columns = list(schema.EXPECTED_SUMMARY_COLUMNS)
    with out_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({c: row.get(c, "") for c in columns})
    log.info("Wrote %d rows (full schema) to %s", len(rows), out_csv)
    return len(rows)


def _main(argv: list[str] | None = None) -> int:
    """CLI: python -m hi2026.ingest_pdf <in.pdf> <out.csv> [--roster summary.txt]."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Convert a State results PDF to CSV. Without --roster, emit a "
        "flat CSV of exactly what the PDF prints. With --roster, join to that "
        "summary.txt and emit the full 21-column State schema (real PDF votes + "
        "roster IDs/structure)."
    )
    parser.add_argument("pdf", type=Path, help="Input results PDF")
    parser.add_argument("csv", type=Path, help="Output CSV path")
    parser.add_argument(
        "--roster", type=Path, default=None,
        help="summary.txt to supply Contest/Candidate IDs and full schema",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    if args.roster:
        n = write_full_summary_csv(args.pdf, args.roster, args.csv)
        print(f"Wrote {n} rows (full schema) to {args.csv}")
    else:
        n = write_pdf_csv(args.pdf, args.csv)
        print(f"Wrote {n} contests to {args.csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
