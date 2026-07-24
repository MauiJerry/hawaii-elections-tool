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

## License

MIT License - see [LICENSE](LICENSE). Copyright (c) 2026 Jerry Isdale.
