"""
---
name: generate_charts_demo
description: Demo - build models from the sample PDF + roster and render pie/bar charts, transparent and composited over the sample background.
version: 0.1
date: 2026-07-23
---

Runnable, credential-free demo of the chart pipeline. It uses the bundled sample
data (a real statewide results PDF + a summary roster) to build Contest/Candidate
models, then writes:

  * out/charts/<key>_pie.png / _bar.png   - transparent, broadcast frame
  * out/charts_on_bg/<key>_*.png          - composited over sample_data/sample_background.png

Run from the repo root:
    python examples/generate_charts_demo.py
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SAMPLE = ROOT / "sample_data"
sys.path.insert(0, str(ROOT))  # make the hi2026 package importable

from hi2026 import charts, ingest, ingest_pdf, mapping, selection  # noqa: E402
from hi2026.pipeline import (  # noqa: E402
    DEFAULT_CANDIDATE_KEY_PATH,
    DEFAULT_SELECTION_PATH,
)


def main() -> int:
    # Roster (structure + IDs, zero votes) overlaid with real votes from the PDF.
    _fieldnames, rows = ingest.read_summary_file(SAMPLE / "summary_sample.txt")
    ingest_pdf.overlay_pdf_votes(rows, SAMPLE / "histatewide_sample.pdf")

    sel = selection.load_selection(DEFAULT_SELECTION_PATH)
    maui_rows, _missing = selection.filter_to_selection(rows, sel)
    cand_key = mapping.load_candidate_key(DEFAULT_CANDIDATE_KEY_PATH)
    contests, candidates, _unmapped = mapping.build_models(maui_rows, sel, cand_key)

    # Transparent charts (for Tricaster keying).
    transparent = ROOT / "out" / "charts"
    n_pie, n_bar = charts.generate_charts(contests, candidates, transparent)
    print(f"Wrote {n_pie} pie + {n_bar} bar transparent charts to {transparent}")

    # Charts composited over the locked broadcast background (the on-air look).
    background = ROOT / "assets" / "chart_background.png"
    on_bg = ROOT / "out" / "charts_on_bg"
    charts.generate_charts(contests, candidates, on_bg, background=background)
    print(f"Composited charts over {background.name} into {on_bg}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
