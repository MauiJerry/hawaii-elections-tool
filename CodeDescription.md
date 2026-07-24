---
title: "HI Elections 2026 Tool - Code Description (As-Built)"
version: 0.2
date: 2026-07-23
author: Jerry Isdale
purpose: As-built code description of the hi2026 election-night results tool - data flow, modules, data model, the PDF fallback, configuration, outputs, delivery, running, and testing.
context: Code generated in collaboration with Claude Code (Anthropic); see the Provenance section.
---

# HI Elections 2026 Tool - Code Description (As-Built)

## Table of Contents

1. [Purpose](#1-purpose)
2. [Data Sources](#2-data-sources)
3. [Pipeline Data Flow](#3-pipeline-data-flow)
4. [Modules](#4-modules)
5. [The PDF Fallback](#5-the-pdf-fallback)
6. [Configuration](#6-configuration)
7. [Outputs](#7-outputs)
8. [Broadcast Delivery - Copy to Tricaster and Printing](#8-broadcast-delivery---copy-to-tricaster-and-printing)
9. [Running the Tool](#9-running-the-tool)
10. [Testing](#10-testing)
11. [Known Limitations](#11-known-limitations)
12. [Provenance and Credits](#12-provenance-and-credits)

---

## 1. Purpose

Election-night results processing for the State of Hawaii 2026 elections, built
for a Maui broadcaster (Akaku Media). Each cycle the tool downloads the State
media-results feed, filters to the Maui + statewide contests of interest, decides
whether the data changed, and produces broadcast artifacts: a NewTek Tricaster
**DataLink** CSV for on-air graphics, a printable results document, and per-race
pie/bar charts. It is designed to poll the State site on a fixed interval on
election night.

## 2. Data Sources

The State's authenticated media-results site publishes several artifacts:

| Artifact | Shape | Role in this tool |
|----------|-------|-------------------|
| `summary.txt` | Tab-delimited, one row per candidate, 21 columns | Primary **roster** (Contest/Candidate IDs, structure). Also the vote source when populated. |
| `media.txt` | Tab-delimited, precinct-level | Saved as `media.csv` for spreadsheet use. |
| Results **PDF** (`histatewide.pdf`, `com.pdf`) | Human-readable summary report | **Fallback vote source** (see section 5). |

During the 2026 test window the `summary.txt` / `media.txt` vote columns shipped
all-zero while the PDF carried real numbers, which is why the PDF fallback exists.

## 3. Pipeline Data Flow

```
  retrieve (HTTP) | local file | in-memory bytes
        |
        v
  ingest.read_summary_bytes ---> (fieldnames, rows)   [schema-validated, fail-loud]
        |
        +--> save summary.csv (spreadsheet-friendly)          [best-effort]
        +--> download media.txt -> media.csv                  [best-effort]
        +--> ingest_pdf.overlay_pdf_votes  (PDF votes onto rows)  [best-effort]
        |
        v
  schema.detect_election_type + assert matches config
        |
        v
  selection.filter_to_selection  ---> Maui subset (by Contest ID)
        |
        v
  detect.evaluate  ---> is-it-new? (content signature on the Maui subset)
        |
        v
  mapping.build_models  ---> Contest / Candidate models (+ tally math)
        |
        v (when new)
  datalink.write_datalink  ---> datalink.csv   (Tricaster keys)
  report.write_report_odt  ---> results_report.odt
  charts.generate_charts   ---> output/charts/*_pie.png, *_bar.png   [best-effort]
```

The "is-it-new" signature is computed on the **Maui subset only**, so an update
that touches a non-Maui contest does not force a re-print.

## 4. Modules

All modules live in the `hi2026` package.

| Module | Responsibility |
|--------|----------------|
| `config.py` | Load `config.env` (non-secret) overlaid with `secrets.local.env` (credentials). Fail loud on missing required config. |
| `retrieve.py` | HTTP Basic-auth download of a feed; treats mid-upload unavailability as transient/retryable. |
| `ingest.py` | Parse the 2026 tab-delimited summary into `(fieldnames, rows)`; fail loud on format drift or a HOLD placeholder. |
| `schema.py` | The canonical 21-column schema; validate columns; classify primary vs general; guard against election-type mismatch. |
| `ingest_pdf.py` | **PDF fallback:** parse the results PDF, match contests to roster IDs by candidate-name set, overlay votes. Also `write_pdf_csv` / `write_full_summary_csv`. |
| `selection.py` | Load the Maui contest-of-interest list (`data/maui_contest_ids.csv`); filter the feed to those Contest IDs; fail loud if none present. |
| `detect.py` | Content-based "is this new?" signature and persistence. |
| `models.py` | `Contest` / `Candidate` dataclasses carrying both mapping keys and live tallies. |
| `mapping.py` | Load the `CandidateKey`; build `Contest`/`Candidate` models; replicate the 2024 tally math (bad-ballot handling, percentages). |
| `datalink.py` | Write the Tricaster DataLink CSV from the models. |
| `report.py` | Write the printable ODT results document. |
| `charts.py` | Render broadcast pie/bar PNGs per contest; optional background compositing. |
| `delivery.py` | Fail-loud broadcast delivery: copy `datalink.csv` (+ charts) to the Tricaster watch folder over SMB, and print the ODT via headless LibreOffice. |
| `alerts.py` | Operator notifications for the loop: prominent banner + terminal bell on new data, quiet heartbeat otherwise, quiet error on a failed cycle. |
| `pipeline.py` | `run_once` orchestrates one cycle; `run_loop` polls on `SLEEP_MINUTES` with alerting and recover-and-retry; `format_report` renders the human summary; `inject_random_votes` is the `--random` test aid. |
| `__main__.py` | CLI entry point (`python -m hi2026`): flag parsing, single-cycle vs loop dispatch, dry-run. |

### 4.1 Data model

Structured data crosses module boundaries as dataclasses, never ad-hoc dicts
(the one exception is the raw parsed summary, which stays a `list[dict]` keyed by
State column name until `mapping.build_models` converts it):

| Dataclass | Module | Carries |
|-----------|--------|---------|
| `Contest` | `models` | A contest's identity, its Tricaster DataLink key/value, and running blank/over/invalid tallies + percentages. |
| `Candidate` | `models` | A candidate's identity (composite `contest_id + candidate_id`), DataLink key/value, and vote tallies + percentage. |
| `MauiContest` | `selection` | One row of the contest-of-interest list: Contest ID + party/title + DataLink key/value. |
| `Config` | `config` | Resolved runtime config + credentials (URLs, flags, folders, Tricaster/print settings). |
| `PdfContest` | `ingest_pdf` | One contest parsed from the PDF: title as printed, party, `[(candidate, votes)]`, blank, over. |
| `OverlayResult` | `ingest_pdf` | Result of overlaying PDF votes onto the roster: mutated rows + match report. |
| `PipelineResult` | `pipeline` | Outcome of one cycle: counts, is-new/signature, output paths, PDF/chart/delivery status, notes. |
| `DeliveryResult` | `delivery` | What delivery did: copied/printed flags, files copied, skip reason. |

## 5. The PDF Fallback

The results PDF prints only: contest title, party, candidate name, **total**
votes, percent, blank total, over total. It has **no** Contest IDs, Candidate
IDs, sequence numbers, mail/in-person split, invalid votes, registered voters,
or precinct counts.

The fallback recovers the missing structure by **joining the PDF to the roster by
candidate name set**: a contest's set of candidate names is unique, so it maps a
PDF contest to a roster Contest ID without depending on the (differently
formatted) contest title. The PDF then supplies the vote numbers; the roster
supplies every ID and structural column. The result is the same row shape the
rest of the pipeline already consumes.

The parser handles both vote-value forms the PDF emits - two lines (`42` then
`79.2%`) and one combined line (`18 100.0%`) - and stops at the
`REGISTRATION AND TURNOUT` section.

The fallback is **best-effort**: if the PDF is unreachable or unparseable it is
logged and skipped, and the run continues on the txt data. It never fails the
cycle.

## 6. Configuration

Two files, single source of truth:

- `config.env` - tracked, non-secret: feed URLs, election type, output folders,
  run flags, and the fallback/chart switches (`USE_PDF_FALLBACK`,
  `RESULTS_PDF_URL`, `MEDIA_URL`, `GENERATE_CHARTS`, `CHART_BACKGROUND`).
- `secrets.local.env` - gitignored, credentials only (`STATE_MEDIA_LOGIN`,
  `STATE_MEDIA_PASSWORD`), located by searching upward from the package.

## 7. Outputs

Written under the configured output/datalink folders each new cycle:

- `datalink/datalink.csv` - Tricaster DataLink key/value pairs for on-air graphics.
- `output/results_report.odt` - printable results document.
- `output/charts/<key>_pie.png`, `<key>_bar.png` - per-contest broadcast charts
  (zero-vote contests are skipped). Composited over the locked chart background
  (`assets/chart_background.png`, Akaku's stars still) when `CHART_BACKGROUND` is
  set; transparent for Tricaster keying when it is blank.
- `output/summary.csv`, `output/media.csv` - the State feeds re-saved as
  spreadsheet-friendly CSV.
- `download/results.pdf` - the fetched results PDF (when the fallback runs live).

## 8. Broadcast Delivery - Copy to Tricaster and Printing

The processing machine produces `datalink.csv` and the chart PNGs locally; those
artifacts then have to reach the on-air systems. There are two delivery paths:
the NewTek **Tricaster** (live graphics) and the **printer** (paper results).

> **Site-identifying details are obscured in this public document** - IP
> addresses (`<TRICASTER_IP>`), the Tricaster host name (`<TRICASTER_HOST>`), the
> SMB share name (`<TRICASTER_SHARE>`), and the printer name (`<STUDIO_PRINTER>`).
> The real values live only in local configuration on the studio machine, not in
> this repo.

### 8.1 Tricaster topology

- **Device:** NewTek Tricaster, host name `<TRICASTER_HOST>`, on the studio LAN at
  `<TRICASTER_IP>`.
- **Transport:** Windows file share (SMB). The Tricaster exposes its session
  drive as the share `<TRICASTER_SHARE>`, which requires authentication with the NewTek
  device account (supplied via config `TRICASTER_USER` / `TRICASTER_PWD`; these
  are the device's default NewTek credentials and are **not** stored in this
  doc or the public repo).

### 8.2 Drop paths (field-validated 2026-07-22)

- **DataLink watch folder (authoritative):**
  `\\<TRICASTER_IP>\<TRICASTER_SHARE>\Sessions\2026 PRIMARY ELECTIONS\DataLink Watch Folder`
  Dropping `datalink.csv` into this folder is what updates the live on-air
  graphics - the Tricaster's DataLink watches this folder and re-reads the CSV.
- **Chart images:** `\\<TRICASTER_IP>\<TRICASTER_SHARE>\temp\ji_temp`
  The per-race pie/bar PNGs are pushed here for the graphics templates to pull.
- **Do NOT use** the top-level share literally named `DataLink Watch Folder` on
  the same host - it points at **stale 2024 data**. Use the session path above
  (or its `\\<TRICASTER_IP>\DataLink Watch` alias, which resolves to the same
  session folder).

### 8.3 Copy mechanism

The copy stage (ported from the 2024 `JI_Code/datalink.py` `copy_to_tricaster`)
is driven by config: `TRICASTER_HOST`, `TRICASTER_PATH`, `TRICASTER_USER`,
`TRICASTER_PWD`. On the Windows processing machine it authenticates to the
`<TRICASTER_SHARE>` share and copies `datalink.csv` (and the chart PNGs to `ji_temp`).

Delivery is **fail-loud** (changed 2026-07-23 from the earlier best-effort
intent): when a Tricaster path is configured and the copy fails - LAN down, share
not mounted, auth failure, unreachable destination - the run raises
`DeliveryError` rather than silently skipping, so a broken on-air path is noticed
immediately. To run without the hardware (dev, or a night you hand-copy), pass
`--no-tricaster` or leave `TRICASTER_PATH` unset; those are clean skips, not
failures. In the polling loop a `DeliveryError` is treated as recoverable: it is
alerted loudly and retried on the next cycle, and because delivery runs **before**
the is-it-new signature is saved, a failed delivery leaves the data marked "new"
so the next cycle re-attempts the whole build + deliver rather than going silent.

**Manual fallback:** the processing PC connects to the Tricaster share via a
multi-step LAN connection (documented in the field-test runbook); `--no-tricaster`
plus a manual copy remains the sneakernet fallback.

### 8.4 Printing

The printable results document is a native ODT (`results_report.odt`, written by
`report.py` via `odfpy` - no Microsoft Word dependency). It is printed with a
headless LibreOffice invocation to the studio printer:

```
soffice --headless "-env:UserInstallation=file:///<isolated-profile>" \
        --pt "<STUDIO_PRINTER>" results_report.odt
```

- The **isolated `-env:UserInstallation` profile is required** - if a LibreOffice
  GUI instance is already running, the headless print/convert silently no-ops.
  `run_once` points it at `<output_folder>/lo_profile`.
- Target printer at Akaku: **<STUDIO_PRINTER>** (exact Windows printer name);
  set via `PRINTER_NAME` (blank prints to the Windows default with `-p`).
- Gated by `ACTUALLY_PRINT=TRUE`. Implemented with a `subprocess` call to
  `soffice` (not the 2024 `pywin32`/`ShellExecute` path); a non-zero exit is
  fail-loud. `SOFFICE_PATH` overrides the default install location.

### 8.5 Status

The full State-site -> parse -> `datalink.csv` -> Tricaster -> on-air path was
**validated on-site 2026-07-22**: a `datalink.csv` dropped into the watch folder
rendered candidate names, votes, percentages, and Blank/Over correctly on the
Tricaster program output. The print step was also validated (a job spooled to the
studio printer). **As of 2026-07-23 the Tricaster copy and auto-print are folded into
`run_once`** (module `hi2026/delivery.py`) as fail-loud stages with the
`--no-tricaster` opt-out - no longer manual/scratchpad steps. The Windows SMB
authentication (`net use`) and the live studio share still need one on-site
confirmation run against the real Tricaster.

## 9. Running the Tool

```bash
pip install -r requirements.txt
# put credentials in secrets.local.env (STATE_MEDIA_LOGIN / STATE_MEDIA_PASSWORD)
python -m hi2026 -v          # one live cycle, or the polling loop if ONE_SHOT=FALSE
```

### 9.1 Command-line parameters (`python -m hi2026`)

| Flag | Effect |
|------|--------|
| *(none)* | Live run. Loops if `ONE_SHOT=FALSE` in config.env, else one cycle. |
| `--loop` | Force the polling loop (overrides `ONE_SHOT`); polls every `SLEEP_MINUTES`. |
| `--once` | Force a single live cycle (overrides `ONE_SHOT`). |
| `--dry-run` | Read a local summary file instead of downloading; no credentials needed. Always a single cycle. |
| `--summary-file PATH` | The local file to ingest with `--dry-run` (default: `state_downloads/summary.txt`). |
| `--state-dir PATH` | Where the is-it-new signature is persisted (default `./state`). |
| `--no-tricaster` | Skip broadcast delivery (Tricaster copy + print). Use when the hardware is not connected, so the fail-loud delivery does not error. |
| `--random` | TEST: inject random vote counts each cycle. Every cycle then looks new, so the new-data alert (bell + banner) fires every cycle - for verifying alerts/graphics without real State data. |
| `-v`, `--verbose` | INFO logging (the alert banner shows regardless). |

Both the loop and a single cycle emit the same two-tier alert: a prominent banner
plus the terminal bell on new data, a quiet heartbeat line when nothing changed.
`--loop` and `--once` are mutually exclusive.

### 9.2 PowerShell launcher (`run_pipeline.ps1`)

`run_pipeline.ps1` (in the package root) is the operator's front door on Windows.
It `cd`s to its own folder, activates a local `.venv` if present, resolves
`python`/`py`, warns if `secrets.local.env` still holds `REPLACEME`, then invokes
`python -m hi2026` - passing its switches straight through. It maps one-to-one:

| PowerShell switch | Passes | 
|-------------------|--------|
| *(none)* | `--loop` (the polling loop) |
| `-Once` | `--once` |
| `-DryRun` | `--dry-run` |
| `-NoTricaster` | `--no-tricaster` |
| `-Random` | `--random` |
| `-Quiet` | omits `-v` (verbose is on by default) |

```powershell
# one cycle, see the alert, exit (no hardware, random test data):
.\run_pipeline.ps1 -Once -Random -NoTricaster
# election-night polling loop with delivery:
.\run_pipeline.ps1
# from another directory, use an absolute path (it self-cd's):
pwsh -ExecutionPolicy Bypass -File C:\...\2026_code\run_pipeline.ps1 -NoTricaster
```

### 9.3 PDF-to-CSV converter (no run)

```bash
python -m hi2026.ingest_pdf results.pdf out.csv                 # flat, PDF-only columns
python -m hi2026.ingest_pdf results.pdf out.csv --roster summary.txt   # full 21-column schema
```

## 10. Testing

`pytest` with milestone markers (`m0`-`m10`) and fail-loud discipline
(`-ra --strict-markers`; fixtures fail rather than skip on missing assets). The
suite runs offline against committed fixtures (a real statewide summary text file
and a real results PDF), covering ingest, schema, detection, selection, mapping,
the DataLink writer, the ODT report, the PDF fallback + CSV export, chart
rendering, the polling loop + alerts (new-data vs heartbeat, `--random`,
recover-and-retry), and fail-loud delivery (Tricaster copy + print).

```bash
cd 2026_code && python -m pytest -q
```

## 11. Known Limitations

- **Mail/in-person split unavailable from the PDF.** The PDF gives only combined
  totals, so when running off the PDF fallback the `Mail Votes` / `In-Person
  Votes` (and Invalid / Registered / precinct) columns remain zero. A populated
  `summary.txt` / `media.txt` feed is the only source for those.
- **Precinct-level PDF not modeled.** The 498-page per-precinct PDF is not parsed
  (the parser has no precinct dimension); use `media.txt` for precinct data.
- **Tricaster SMB auth unverified off-hardware.** The Tricaster copy + print are
  folded into `run_once` (section 8) and tested at the logic level, but the live
  `net use` authentication to the real studio share still needs one on-site
  confirmation run.
- **Federal / national roll-up** (US House/Senate totals, national President) is
  a separate manual-entry stage, not produced by this tool.

## 12. Provenance and Credits

The bulk of this codebase and its documentation were generated in an interactive
pair-programming collaboration with **Claude Code (Anthropic)**, directed,
reviewed, and accepted by Jerry Isdale (Akaku Media's technical consultant). The
design decisions, the 2024-tool port choices, the field-test findings, and the
fail-loud / best-effort policies are Jerry's; Claude Code produced most of the
implementation, tests, and prose under that direction. Commits authored in the
sessions carry a `Co-Authored-By: Claude` trailer recording this.

- **Generated by:** Claude Code (Anthropic), under Jerry Isdale's direction.
- **Peer-reviewed by:** Jerry Isdale (design, on-air/field validation at Akaku).
- **Predecessor:** ported/hardened from the 2024 `Elections2024/JI_Code` tool.
- **Verification:** offline pytest suite (`m0`-`m10`) plus on-site Tricaster and
  print validation (2026-07-22) and live State-feed / PDF-fallback runs.
