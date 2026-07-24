# Hawaii Elections 2026 - Media Results Tool (`hi2026`)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![Tests](https://img.shields.io/badge/tests-78%20passing-brightgreen.svg)
![Platform](https://img.shields.io/badge/platform-Windows-lightgrey.svg)

Election-night results processing for State of Hawaii elections, built for a Maui
broadcaster. It downloads the State media-results feed, filters to the contests
of interest, decides whether the data changed, and produces broadcast artifacts:
a NewTek **Tricaster DataLink** CSV for on-air graphics, a printable results
document, and per-race pie/bar charts.

It also includes a **PDF fallback**: when the State's text feed is served without
vote numbers (as happened during the 2026 test window) but the PDF report has
them, the tool parses the PDF and reconstructs the full results.

> Built for Akaku Media (Maui). Consumes the State of Hawaii Office of Elections
> media-results feed. Not affiliated with or endorsed by the Office of Elections.

## Features

- Download + fail-loud parse of the State Statewide Summary feed (`summary.txt`).
- Schema validation with primary/general detection.
- Filter to a configurable list of contests of interest (by Contest ID).
- Content-based "is this new?" detection (avoids false re-prints when only the
  file timestamp changes).
- Tricaster DataLink CSV + printable ODT report output.
- Broadcast pie/bar chart rendering, with optional background compositing.
- **PDF fallback**: parse the results PDF and overlay its votes onto the roster,
  matched by candidate name set (title-independent). Includes a PDF-to-CSV
  converter (`python -m hi2026.ingest_pdf`).
- Spreadsheet-friendly CSV copies of the State text feeds.

## Quickstart

```bash
pip install -r requirements.txt

# Configure credentials: edit secrets.local.env and replace the REPLACEME
# placeholders with your media-results login/password (do not commit real ones).

# Convert a results PDF to CSV (no credentials needed - try it on the sample):
python -m hi2026.ingest_pdf sample_data/histatewide_sample.pdf out.csv
python -m hi2026.ingest_pdf sample_data/histatewide_sample.pdf full.csv \
    --roster sample_data/summary_sample.txt   # full 21-column schema

# Render charts from the bundled sample (no credentials needed):
python examples/generate_charts_demo.py
#   -> out/charts/         transparent pie + bar PNGs (broadcast frame)
#   -> out/charts_on_bg/   the same charts composited over assets/chart_background.png

# Run one live cycle (requires credentials + config.env URLs):
python -m hi2026 -v
```

> Charts composite over `assets/chart_background.png` (the broadcast background) when
> `CHART_BACKGROUND` is set in `config.env`; leave it blank for transparent charts
> that a switcher keys over its own background.

## How the PDF fallback works

The results PDF prints only contest title, party, candidate name, total votes,
percent, and blank/over totals - it has **no** Contest IDs, Candidate IDs, or
mail/in-person split. The tool recovers the missing identifiers by joining each
PDF contest to the roster (`summary.txt`) **by its set of candidate names**, which
is unique per contest and independent of how the title is formatted. The PDF then
supplies the vote numbers and the roster supplies every ID, yielding the same row
shape the rest of the pipeline consumes.

The mail-vs-in-person split, invalid votes, and precinct counts are not printed in
the PDF, so those columns remain zero when running off the fallback - a populated
text feed is the only source for them.

## Testing

```bash
python -m pytest -q
```

The suite runs fully offline against committed fixtures (a real State summary text
file and a real results PDF) with fail-loud discipline - fixtures fail rather than
skip when an asset is missing.

## Layout

```
hi2026/          the package (see CodeDescription.md for a module-by-module description)
data/            contest-of-interest list + Tricaster key mappings
tests/           pytest suite + fixtures (markers m0-m9)
sample_data/     a real statewide results PDF + summary text sample + derived CSVs
config.env       non-secret runtime config (URLs, flags)
CodeDescription.md       architecture / as-built description
```

## Configuration

`config.env` holds non-secret runtime config (feed URLs, election type, output
folders, fallback/chart switches). Credentials live only in `secrets.local.env`,
which ships with `REPLACEME` placeholders - replace them with your real login and
password, and do not commit real credentials.

## Adapting to another county or state

This tool ships configured for **Maui**, but nothing about Maui is hardcoded into
the logic. Contest selection is done purely by **State Contest ID** through a pair
of CSV mapping files - there is no county filter in the code. Retargeting to
another Hawaii county (e.g. **Kauai**) is a **data + config** task, not a code
rewrite. Retargeting to another *state* is larger because the feed parser encodes
Hawaii's file format (see "Different state entirely" at the end).

The steps below are written for an AI coding assistant doing the port. Follow them
in order.

### What stays the same vs what you change

| Layer | Same-state, different county (Kauai) | Different state |
|-------|--------------------------------------|-----------------|
| Feed download (`retrieve.py`) | unchanged | rewrite (new host/auth) |
| Ingest + schema (`ingest.py`, `schema.py`) | unchanged (same State format) | rewrite (new columns/delimiter) |
| PDF fallback (`ingest_pdf.py`) | unchanged | rewrite (new PDF layout) |
| "Is it new?" detector (`detect.py`) | unchanged | review signature columns |
| Contest selection (`data/*.csv`) | **replace** | replace |
| Config (`config.env`, `secrets.local.env`) | **edit** | edit |
| Chart background (`assets/`) | **replace** | replace |
| Report/label strings | **edit one line** | edit |

### Worked example: retarget Maui -> Kauai

You are retargeting `hi2026` from Maui to Kauai on the same Hawaii State feed.

**Step 1 - Get Kauai's Contest IDs from a real State summary.**
Selection is by numeric Contest ID, never by title: the State feed lists every
county's `Mayor` race under the identical title with no county column - only the
Contest ID distinguishes them (Maui Mayor = `568`, Kauai Mayor = `374`). Run a
dry-run against a summary and read the full contest list (the bundled sample is a
real statewide summary that includes every county):

```bash
python -m hi2026 --dry-run --summary-file sample_data/summary_sample.txt -v
```

From that feed, collect every Contest ID that belongs to Kauai plus the statewide
races the broadcast wants (US House, US Senate, Governor, OHA, State
constitutional questions, etc.). These IDs drive everything downstream.

**Step 2 - Obtain the broadcaster's Tricaster DataLink template.**
The on-air `%key%` names are defined by the *broadcaster's* Tricaster project, not
by the State. Get their authoritative DataLink CSV (the analog of
`data/datalink_sample.2026-primary.csv`). It is the source of truth for every
`DataLink Key` / `DataLink Value` you will emit. Do not invent key names.

**Step 3 - Rebuild `data/maui_contest_ids.csv` (contest selection + contest keys).**
This file both *selects* the contests and carries their contest-level DataLink
mapping. One row per contest, columns exactly:

| Column | Meaning |
|--------|---------|
| `Contest ID` | State Contest ID (Kauai/statewide, from Step 1) |
| `Contest Party` | party segment for primaries (`D`/`R`/`N`/`G`...), blank for general |
| `Contest Title` | display title (comma-free is safest for Tricaster) |
| `DataLink Key` | the broadcaster's `%key%` for the contest (from Step 2) |
| `DataLink Value` | on-air display string for the contest |

Row order is broadcast order. Duplicate Contest IDs fail loud.

**Step 4 - Rebuild `data/CandidateKey.csv` (per-candidate key mapping).**
One row per candidate, columns exactly:

| Column | Meaning |
|--------|---------|
| `#Contest ID` | State Contest ID (matches Step 3) |
| `Candidate ID` | State Candidate ID (unique within the contest) |
| `Candidate Name` | roster name (documentation aid) |
| `DataLinkID` | the broadcaster's candidate `%key%` (e.g. `Mayor-KAU-candidate-01`) |
| `DataLinkValue` | on-air display name |
| `Contest Party` | party segment (primaries) |

Candidate on-air order is the sort order of `DataLinkID`, so zero-pad the numeric
suffix (`-01`, `-02`, ...). A candidate present in the feed but missing from this
file is reported as unmapped (surfaced, not fatal) and its Tricaster slot stays
empty - so map every candidate you intend to show.

> **Generating Steps 3-4:** join the broadcaster's DataLink template (keys)
> against a real State summary (Contest/Candidate IDs), matching candidates by
> normalized name. See `data/README.md` for the regeneration procedure.

**Step 5 - Keep the default filenames, or point the pipeline at new ones.**
The pipeline defaults to `data/maui_contest_ids.csv` and `data/CandidateKey.csv`
(`DEFAULT_SELECTION_PATH` / `DEFAULT_CANDIDATE_KEY_PATH` in `pipeline.py`). The
simplest port replaces the *contents* of those two files and leaves the names
alone. If you prefer county-specific names (e.g. `kauai_contest_ids.csv`), pass
them explicitly via `run_once(selection_path=..., candidate_key_path=...)`.

**Step 6 - Swap the chart background.**
Replace `assets/chart_background.png` with the broadcast's locked background (same
pixel dimensions as the Tricaster key), or set `CHART_BACKGROUND=` (blank) in
`config.env` for transparent charts the switcher keys over its own background.

**Step 7 - Edit `config.env`.**
Same Hawaii feed, so the `SUMMARY_URL` / `MEDIA_URL` / `STATE_MEDIA_BASE_URL`
stay. Set:

- `ELECTION_TYPE=primary` or `general` (drives schema validation; primaries are
  party-segmented).
- `RESULTS_PDF_URL` - the statewide PDF covers all counties' statewide contests;
  point here at a county-specific PDF if the State publishes one the broadcast
  prefers. Leave `USE_PDF_FALLBACK=TRUE` (the State text feed shipped all-zero
  votes during the 2026 test window; the PDF carried the real numbers).
- `DATALINK_FOLDER` / `OUTPUT_FOLDER` / `PRINTER_NAME` - local output + printer.
- `ONE_SHOT` / `SLEEP_MINUTES` - single cycle vs election-night polling loop.
- `ACTUALLY_PRINT` - keep `FALSE` until you are on the broadcast machine.

**Step 8 - Edit `secrets.local.env` (gitignored; ships with `REPLACEME`).**
`STATE_MEDIA_LOGIN` / `STATE_MEDIA_PASSWORD` (the State media-results
credentials), and the site-identifying Tricaster delivery keys: `TRICASTER_PATH`
(UNC path to the DataLink watch folder), `TRICASTER_USER`, `TRICASTER_PWD`,
optional `TRICASTER_CHARTS_PATH`, and `SOFFICE_PATH` (LibreOffice, for printing).
Never commit real credentials.

**Step 9 - Relabel the printed report.**
The one hardcoded county/year string in output is the report title in
`pipeline.py`:

```python
title=f"Hawaii 2026 {detected.capitalize()} Election - Maui Results",
```

Change `Maui` (and the year) to match your county. Console/log lines that mention
"Maui" are cosmetic and optional to change.

**Step 10 - Validate.**
Run the fail-loud suite and a dry-run against a real summary that includes your
county:

```bash
python -m pytest -q
python -m hi2026 --dry-run --summary-file sample_data/summary_sample.txt -v
```

The dry-run must report your selected contests as present. If it raises "None of
the N selected contests appear in the feed," your Contest IDs are wrong for that
summary (wrong file, or wrong IDs). Run it twice to confirm the "no change"
detector fires on identical data.

### Different state entirely

A non-Hawaii state changes the *feed format*, not just the mappings. Beyond
Steps 3-10 you must also rework:

- `retrieve.py` - new host, URL scheme, and authentication.
- `ingest.py` + `schema.py` - the State summary's delimiter, header/format marker,
  encoding, and column names are Hawaii-specific and validated fail-loud.
- `ingest_pdf.py` - the PDF-fallback parser is tuned to Hawaii's results-PDF
  layout; a different PDF needs a new parser.
- `detect.py` - confirm the "is it new?" signature is built from columns your feed
  actually provides.

Everything from the contest-selection CSVs onward (Steps 3-9) is format-agnostic
and carries over unchanged once the parser produces the same row shape.

## License

MIT License - see [LICENSE](LICENSE). Copyright (c) 2026 Jerry Isdale.
