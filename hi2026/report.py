"""
---
name: report
description: Write the printable Maui results report as native OpenDocument Text (.odt) from Contest/Candidate models.
version: 0.1
date: 2026-07-22
---

Ported from the 2024 JI_Code makeDocx.generate_opendoc (which, despite its name,
emitted a .docx via python-docx). This module emits native ODT via odfpy instead:

  * no Microsoft Word dependency (the production laptop may not have Word),
  * no DOCX -> ODT conversion pass (LibreOffice is used only to PRINT, not build).

Layout: a title line, then per contest a shaded heading and a
Candidate / Votes / Percentage table sorted high-to-low, followed by the
Blank/Over/Invalid line. Contests are emitted in the order given.

``odf`` is imported lazily inside the writer (mirroring retrieve.py's lazy
``requests`` import) so importing this module - and the pipeline - does not hard
-require odfpy for cycles that never build a report.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from pathlib import Path
from typing import Sequence

from .models import Candidate, Contest

log = logging.getLogger(__name__)

REPORT_FILENAME = "results_report.odt"  # default output filename for the ODT report


def write_report_odt(
    contests: Sequence[Contest],
    candidates: Sequence[Candidate],
    out_path: Path,
    *,
    title: str = "Election Results - Maui",
    timestamp: str = "",
) -> Path:
    """Write the printable results report as native ODT.

    Args:
        contests: Contests of interest, in display order, carrying blank/over
            tallies and their on-air display value.
        candidates: Candidates of interest, grouped onto contests by contest_id
            and rendered sorted by total_votes descending.
        out_path: Destination .odt path. Parent directories are created.
        title: Report title line (e.g. "Hawaii 2026 Primary - Maui Results").
        timestamp: Optional timestamp string appended to the title line. Passed
            in (not read from the clock) so callers control it and tests stay
            deterministic.

    Returns:
        The path written.

    Raises:
        ImportError: If odfpy is not installed (report output requires it).
        OSError: If the file cannot be written.
    """
    from odf.opendocument import OpenDocumentText
    from odf.style import (Style, TextProperties, ParagraphProperties,
                           TableColumnProperties, TableCellProperties, TableProperties)
    from odf.text import H, P, Span
    from odf.table import Table, TableColumn, TableRow, TableCell

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    by_contest: dict[str, list[Candidate]] = defaultdict(list)
    for cand in candidates:
        by_contest[cand.contest_id].append(cand)

    doc = OpenDocumentText()

    title_s = Style(name="TitleP", family="paragraph")
    title_s.addElement(TextProperties(fontsize="14pt", fontweight="bold", fontfamily="Arial"))
    doc.styles.addElement(title_s)

    head_s = Style(name="ContestH", family="paragraph")
    head_s.addElement(TextProperties(fontsize="16pt", fontweight="bold", fontfamily="Arial"))
    head_s.addElement(ParagraphProperties(margintop="0.25cm", marginbottom="0.1cm",
                                          backgroundcolor="#d3d3d3"))
    doc.styles.addElement(head_s)

    boi_s = Style(name="BoiP", family="paragraph")
    boi_s.addElement(TextProperties(fontsize="12pt", fontfamily="Arial"))
    boi_s.addElement(ParagraphProperties(marginbottom="0.35cm"))
    doc.styles.addElement(boi_s)

    bold_t = Style(name="BoldT", family="text")
    bold_t.addElement(TextProperties(fontweight="bold", fontfamily="Arial", fontsize="12pt"))
    doc.styles.addElement(bold_t)

    cell_t = Style(name="CellT", family="text")
    cell_t.addElement(TextProperties(fontfamily="Arial", fontsize="12pt"))
    doc.styles.addElement(cell_t)

    wcol = Style(name="wcol", family="table-column")
    wcol.addElement(TableColumnProperties(columnwidth="11cm"))
    doc.automaticstyles.addElement(wcol)
    ncol = Style(name="ncol", family="table-column")
    ncol.addElement(TableColumnProperties(columnwidth="3cm"))
    doc.automaticstyles.addElement(ncol)
    cell_s = Style(name="cellS", family="table-cell")
    cell_s.addElement(TableCellProperties(border="0.5pt solid #808080", padding="0.06cm"))
    doc.automaticstyles.addElement(cell_s)
    tbl_s = Style(name="tblS", family="table")
    tbl_s.addElement(TableProperties(width="17cm", marginbottom="0.15cm"))
    doc.automaticstyles.addElement(tbl_s)

    def cell(text: str, textstyle) -> "TableCell":
        tc = TableCell(stylename=cell_s)
        p = P()
        p.addElement(Span(stylename=textstyle, text=text))
        tc.addElement(p)
        return tc

    title_line = f"{title}   {timestamp}".strip()
    tp = P(stylename=title_s)
    tp.addText(title_line)
    doc.text.addElement(tp)

    for contest in contests:
        cands = sorted(by_contest.get(contest.contest_id, []),
                       key=lambda c: c.total_votes, reverse=True)
        if not cands:
            continue
        doc.text.addElement(
            H(outlinelevel=1, stylename=head_s,
              text=contest.datalink_value or contest.contest_title)
        )

        table = Table(name=contest.datalink_id or contest.contest_id, stylename=tbl_s)
        table.addElement(TableColumn(stylename=wcol))
        table.addElement(TableColumn(stylename=ncol))
        table.addElement(TableColumn(stylename=ncol))

        hr = TableRow()
        for txt in ("Candidate", "Votes", "Percentage"):
            hr.addElement(cell(txt, bold_t))
        table.addElement(hr)

        for c in cands:
            tr = TableRow()
            tr.addElement(cell(c.datalink_value or c.candidate_name, cell_t))
            tr.addElement(cell(f"{c.total_votes:,}", cell_t))
            tr.addElement(cell(f"{c.percent_votes:.1f}%", cell_t))
            table.addElement(tr)
        doc.text.addElement(table)

        boi = P(stylename=boi_s)
        boi.addText(f"Blank/Over/Invalid: {contest.bad_boi:,}  "
                    f"({contest.percent_bad_boi:.1f}%)")
        doc.text.addElement(boi)

    doc.save(out_path)
    log.info("ODT report written to %s (%d contests)", out_path, len(contests))
    return out_path
