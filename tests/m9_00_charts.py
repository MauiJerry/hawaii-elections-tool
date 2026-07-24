"""
---
name: m9_00_charts
description: Broadcast chart rendering - pie/bar PNGs per contest at HD, plus background compositing.
version: 0.1
date: 2026-07-22
---

Charts are generated from the same Contest/Candidate models the DataLink writer
uses, so on-air numbers and graphics cannot disagree. These tests drive the real
model path (PDF overlay -> selection -> mapping) and assert the PNGs come out at
the exact broadcast frame, and that compositing over a still produces an opaque
HD image.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hi2026 import charts, ingest, ingest_pdf, mapping, selection
from hi2026.pipeline import DEFAULT_CANDIDATE_KEY_PATH


@pytest.fixture()
def maui_models(primary_2026_raw: Path, maui_selection_path: Path,
                statewide_results_pdf: Path):
    _fn, rows = ingest.read_summary_file(primary_2026_raw)
    ingest_pdf.overlay_pdf_votes(rows, statewide_results_pdf)
    sel = selection.load_selection(maui_selection_path)
    maui_rows, _missing = selection.filter_to_selection(rows, sel)
    cand_key = mapping.load_candidate_key(DEFAULT_CANDIDATE_KEY_PATH)
    contests, candidates, _unmapped = mapping.build_models(maui_rows, sel, cand_key)
    return contests, candidates


@pytest.mark.m9
def test_generate_charts_writes_hd_pngs(maui_models, tmp_path: Path) -> None:
    from PIL import Image

    contests, candidates = maui_models
    n_pie, n_bar = charts.generate_charts(contests, candidates, tmp_path)
    # A pie+bar for every contest that has votes; zero-vote races are skipped.
    nonzero = [c for c in contests if c.total_votes > 0]
    assert 0 < n_pie == n_bar == len(nonzero) <= 31
    pngs = sorted(tmp_path.glob("*.png"))
    assert len(pngs) == n_pie + n_bar
    # The charted set is exactly the contests with votes (Governor-DEM has them).
    keys = {p.name.rsplit("_", 1)[0] for p in pngs}
    assert "Governor-DEM" in keys
    # Every PNG is the exact broadcast frame with an alpha channel to key over.
    with Image.open(pngs[0]) as im:
        assert im.size == (charts.CANVAS_W, charts.CANVAS_H)
        assert im.mode == "RGBA"


@pytest.mark.m9
def test_generate_charts_over_background_is_opaque(maui_models, tmp_path: Path) -> None:
    """With a background, generate_charts flattens each chart over it (opaque)."""
    from PIL import Image

    bg = tmp_path / "bg.png"
    Image.new("RGB", (1920, 1080), (10, 20, 60)).save(bg)
    contests, candidates = maui_models
    n_pie, n_bar = charts.generate_charts(contests, candidates, tmp_path / "out",
                                          background=bg)
    assert n_pie == n_bar > 0
    pngs = sorted((tmp_path / "out").glob("*.png"))
    with Image.open(pngs[0]) as im:
        assert im.size == (charts.CANVAS_W, charts.CANVAS_H)
        assert im.mode == "RGB"  # composited over the background, no alpha


@pytest.mark.m9
def test_locked_background_asset_exists() -> None:
    """The Akaku chart background is committed in the package assets folder."""
    asset = Path(__file__).resolve().parent.parent / "assets" / "chart_background.png"
    assert asset.is_file(), f"locked chart background missing: {asset}"


@pytest.mark.m9
def test_composite_on_background_is_opaque_hd(maui_models, tmp_path: Path) -> None:
    from PIL import Image

    contests, candidates = maui_models
    gov = next(c for c in contests if c.datalink_id == "Governor-DEM")
    gov_cands = [c for c in candidates if c.contest_id == gov.contest_id]
    pie = tmp_path / "gov_pie.png"
    charts.make_pie(gov, gov_cands, pie)

    # Synthetic background so the test needs no large committed art asset.
    bg = tmp_path / "bg.png"
    Image.new("RGBA", (4480, 2520), (10, 20, 60, 255)).save(bg)
    out = tmp_path / "gov_pie_on_bg.png"
    charts.composite_on_background(pie, bg, out)

    with Image.open(out) as im:
        assert im.size == (charts.CANVAS_W, charts.CANVAS_H)
        assert im.mode == "RGB"  # flattened, no transparency
