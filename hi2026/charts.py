"""
---
name: charts
description: Render per-race broadcast pie + horizontal-bar PNGs from Contest/Candidate models, with optional background compositing.
version: 0.1
date: 2026-07-22
dependencies: matplotlib>=3.7, pillow>=10.0
---

Promoted from the 2026-07-22 scratchpad chart generator (field-approved at Akaku)
into the package. For each contest it writes two transparent 1920x1080 PNGs sized
to key over video:

  * <key>_pie.png - pie of candidate shares plus a Blank/Over slice.
  * <key>_bar.png - horizontal bars, leader on top, Blank/Over at the bottom.

A candidate keeps the SAME color in both charts. Labels are bold white with a
black outline so they read over any background. ``composite_on_background`` lays
a transparent chart over a still (the broadcaster's star/island art) for previews or a
baked-in look.

Inputs are the Contest/Candidate models from mapping.build_models - so the same
models the DataLink writer serializes drive the charts, keeping on-air numbers
and graphics from ever disagreeing.
"""

from __future__ import annotations

import io
import logging
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.patheffects as pe  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from .models import Candidate, Contest  # noqa: E402

log = logging.getLogger(__name__)

# Broadcast canvas: exact HD frame + title-safe border.
CANVAS_W, CANVAS_H = 1920, 1080
SAFE = 0.05  # 5% margin all around -> content confined to the inner 90%.
TITLE_STRIP = 0.09  # fraction of canvas height reserved for the pie title.
TITLE_FONT_PATH = r"C:\Windows\Fonts\arialbd.ttf"  # bold face for the pie title strip

# Akaku broadcast palette (supplied 2026-07-23). Ordered to spread hue families
# so adjacent candidate slices/bars stay distinct rather than clustering the two
# oranges / three greens / four blues that arrive together in the source list.
# Index i is stable across a contest's pie and bar.
CAND_COLORS = [
    "#B5565A",  # Red #1
    "#5A86BE",  # Blue #3
    "#C98545",  # Orange #2
    "#75935C",  # Green #2
    "#8C6CB8",  # Purple #2
    "#C8A54A",  # Yellow #1
    "#4B8D8F",  # Blue #1
    "#C46F54",  # Orange #1
    "#4F8066",  # Green #3
    "#6864B8",  # Purple #1
    "#4F68A8",  # Blue #4
    "#D1BE66",  # Yellow #2
    "#9EB47A",  # Green #1
    "#A35B8A",  # Purple #3
    "#5A9FB2",  # Blue #2
]
BLANKOVER_COLOR = "#8B939E"  # Gray #1 - the Blank/Over slice/bar
# Black outline behind label text so it reads over any background.
STROKE = [pe.withStroke(linewidth=3.5, foreground="black")]


def _title_font(px: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(TITLE_FONT_PATH, px)
    except OSError:  # font missing - fall back to matplotlib's bundled bold face
        import matplotlib.font_manager as fm

        return ImageFont.truetype(fm.findfont(fm.FontProperties(weight="bold")), px)


def _save_broadcast(fig, out_path: Path) -> None:
    """Fit fig centered inside the inner (1-2*SAFE) of a fixed 1920x1080
    transparent canvas so every PNG is exactly HD with a 5% title-safe border,
    regardless of the chart's own label extents."""
    buf = io.BytesIO()
    fig.savefig(buf, format="png", transparent=True, bbox_inches="tight", dpi=150)
    plt.close(fig)
    buf.seek(0)
    chart = Image.open(buf).convert("RGBA")
    safe_w = int(CANVAS_W * (1 - 2 * SAFE))
    safe_h = int(CANVAS_H * (1 - 2 * SAFE))
    chart.thumbnail((safe_w, safe_h), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    x = (CANVAS_W - chart.width) // 2
    y = (CANVAS_H - chart.height) // 2
    canvas.alpha_composite(chart, (x, y))
    canvas.save(out_path)


def _save_pie_broadcast(fig, title: str, out_path: Path) -> None:
    """Composite a pie so the title sits in its OWN reserved strip at the top of
    the safe zone and the whole pie (slice labels included) sits below it - so no
    slice label can ever land in the title box."""
    buf = io.BytesIO()
    fig.savefig(buf, format="png", transparent=True, bbox_inches="tight", dpi=150)
    plt.close(fig)
    buf.seek(0)
    pie = Image.open(buf).convert("RGBA")

    canvas = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    sx0 = int(CANVAS_W * SAFE)
    sy0 = int(CANVAS_H * SAFE)
    safe_w = CANVAS_W - 2 * sx0
    safe_h = CANVAS_H - 2 * sy0
    strip_h = int(CANVAS_H * TITLE_STRIP)

    pie_w, pie_h = safe_w, safe_h - strip_h
    fitted = pie.copy()
    fitted.thumbnail((pie_w, pie_h), Image.Resampling.LANCZOS)
    px = sx0 + (pie_w - fitted.width) // 2
    py = sy0 + strip_h + (pie_h - fitted.height) // 2
    canvas.alpha_composite(fitted, (px, py))

    draw = ImageDraw.Draw(canvas)
    font = _title_font(int(strip_h * 0.62))
    stroke = max(2, int(strip_h * 0.05))
    bbox = draw.textbbox((0, 0), title, font=font, stroke_width=stroke)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = sx0 + (safe_w - tw) // 2 - bbox[0]
    ty = sy0 + (strip_h - th) // 2 - bbox[1]
    draw.text((tx, ty), title, font=font, fill="white",
              stroke_width=stroke, stroke_fill="black")
    canvas.save(out_path)


def _title(contest: Contest) -> str:
    return contest.datalink_value or contest.contest_title


def make_pie(
    contest: Contest, cands: list[Candidate], out_path: Path
) -> None:
    """Write a broadcast pie PNG for one contest to out_path."""
    labels, values, slice_colors = [], [], []
    for i, c in enumerate(cands):
        labels.append(f"{c.datalink_value or c.candidate_name}\n"
                      f"{c.percent_votes:.1f}%  ({c.total_votes:,})")
        values.append(c.total_votes)
        slice_colors.append(CAND_COLORS[i % len(CAND_COLORS)])
    if contest.bad_boi > 0:
        labels.append(f"Blank/Over\n{contest.percent_bad_boi:.1f}%  ({contest.bad_boi:,})")
        values.append(contest.bad_boi)
        slice_colors.append(BLANKOVER_COLOR)

    fig, ax = plt.subplots(figsize=(10, 10), dpi=150)
    fig.patch.set_alpha(0.0)
    ax.pie(
        values, colors=slice_colors, startangle=45, counterclock=False,
        wedgeprops={"edgecolor": "white", "linewidth": 2},
        labels=labels, labeldistance=1.10,
        textprops={"color": "white", "fontsize": 15, "fontweight": "bold",
                   "ha": "center", "path_effects": STROKE},
    )
    ax.set_aspect("equal")
    _save_pie_broadcast(fig, _title(contest), out_path)


def make_bar(
    contest: Contest, cands: list[Candidate], out_path: Path
) -> None:
    """Write a broadcast horizontal-bar PNG for one contest to out_path."""
    # Each candidate keeps its pie color; leader on top; Blank/Over last.
    colored = list(zip(cands, (CAND_COLORS[i % len(CAND_COLORS)]
                               for i in range(len(cands)))))
    entries = sorted(colored, key=lambda cc: cc[0].total_votes, reverse=True)
    names = [(c.datalink_value or c.candidate_name) for c, _ in entries]
    values = [c.total_votes for c, _ in entries]
    pcts = [c.percent_votes for c, _ in entries]
    bar_colors = [col for _, col in entries]
    if contest.bad_boi > 0:
        names.append("Blank/Over")
        values.append(contest.bad_boi)
        pcts.append(contest.percent_bad_boi)
        bar_colors.append(BLANKOVER_COLOR)

    n = len(values)
    fig, ax = plt.subplots(figsize=(12, max(4.5, 0.9 * n + 2)), dpi=110)
    fig.patch.set_alpha(0.0)
    ax.patch.set_alpha(0.0)

    y = list(range(n))
    ax.barh(y, values, color=bar_colors, edgecolor="white", linewidth=1.5, height=0.72)
    ax.set_yticks(y)
    ax.set_yticklabels(names, color="white", fontsize=17, fontweight="bold")
    for lbl in ax.get_yticklabels():
        lbl.set_path_effects(STROKE)
    ax.invert_yaxis()  # leader at top

    vmax = max(values) if values else 1
    ax.set_xlim(0, vmax * 1.20)
    for yi, (v, p) in enumerate(zip(values, pcts)):
        ax.text(v + vmax * 0.02, yi, f"{p:.1f}%  ({v:,})", va="center", ha="left",
                color="white", fontsize=16, fontweight="bold", path_effects=STROKE)

    ax.set_title(_title(contest), color="white", fontsize=24, fontweight="bold",
                 pad=16, path_effects=STROKE, loc="left")
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.set_xticks([])
    ax.tick_params(length=0)
    _save_broadcast(fig, out_path)


def generate_charts(
    contests: list[Contest],
    candidates: list[Candidate],
    out_dir: Path,
    background: Path | None = None,
) -> tuple[int, int]:
    """Write a pie and a bar PNG per contest into out_dir.

    Args:
        contests: Contest models (from mapping.build_models).
        candidates: Candidate models for those contests.
        out_dir: Destination directory (created if absent). Files are named
            ``<datalink_id or contest_id>_pie.png`` / ``_bar.png``.
        background: Optional still to composite each chart over (Akaku's locked
            chart background). When None, charts stay transparent for keying;
            when given, each PNG is flattened over the background (opaque).

    Returns:
        (n_pie, n_bar) counts written. Contests with no candidates, or with zero
        total votes (nothing to chart yet - common early on election night), are
        skipped.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    bg = Path(background) if background else None
    if bg is not None and not bg.is_file():
        log.warning("Chart background not found, rendering transparent: %s", bg)
        bg = None
    by_contest: dict[str, list[Candidate]] = {}
    for c in candidates:
        by_contest.setdefault(c.contest_id, []).append(c)

    n_pie = n_bar = n_skipped = 0
    for contest in contests:
        cands = by_contest.get(contest.contest_id, [])
        if not cands or contest.total_votes <= 0:
            n_skipped += 1
            continue
        key = contest.datalink_id or contest.contest_id
        for kind, make in (("pie", make_pie), ("bar", make_bar)):
            path = out_dir / f"{key}_{kind}.png"
            make(contest, cands, path)
            if bg is not None:
                composite_on_background(path, bg, path)  # flatten over the bg
        n_pie += 1
        n_bar += 1
    log.info("Generated %d pie + %d bar PNGs in %s%s (%d zero-vote contests skipped)",
             n_pie, n_bar, out_dir,
             f" over {bg.name}" if bg else "", n_skipped)
    return n_pie, n_bar


def composite_on_background(
    chart_png: Path, background: Path, out_path: Path
) -> None:
    """Lay a transparent chart PNG over a still background and save to out_path.

    The background is resized (cover-fit) to the 1920x1080 chart frame, then the
    chart is alpha-composited on top. Use for previews or a baked-in look when a
    transparent key is not wanted.
    """
    chart = Image.open(chart_png).convert("RGBA")
    bg = Image.open(background).convert("RGBA")
    # Cover-fit the background to the chart frame (crop overflow, no distortion).
    cw, ch = chart.size
    scale = max(cw / bg.width, ch / bg.height)
    bg = bg.resize((round(bg.width * scale), round(bg.height * scale)),
                   Image.Resampling.LANCZOS)
    left = (bg.width - cw) // 2
    top = (bg.height - ch) // 2
    bg = bg.crop((left, top, left + cw, top + ch))
    bg.alpha_composite(chart)
    bg.convert("RGB").save(out_path)
