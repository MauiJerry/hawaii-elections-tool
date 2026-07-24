"""
---
name: ingest
description: Read a local 2026 State summary file into (fieldnames, rows) - strip, tab-parse, schema-validate.
version: 0.2
date: 2026-07-09
---

Targets the 2026 State file format ONLY (confirmed against the real
2026-07-09 primary download):

  * Encoding : ASCII / UTF-8 (a leading BOM is tolerated).
  * Marker   : first line begins "#FormatVersion 1".
  * Delimiter: TAB (TSV).
  * Header   : data starts at the line beginning "#Contest ID"; the marker line
               before it is skipped.

Anything that does not match fails loud rather than being silently mis-parsed -
including the older 2024 comma/UTF-16 format, which is intentionally no longer
supported.
"""

from __future__ import annotations

import csv
import io
import logging
from pathlib import Path

from . import schema

log = logging.getLogger(__name__)


class IngestError(ValueError):
    """Raised when a summary file cannot be read/recognized as the 2026 format."""


class HoldError(IngestError):
    """Raised when the State has posted a placeholder instead of real results."""


def decode_bytes(raw: bytes) -> str:
    """Decode 2026 summary bytes as UTF-8 (tolerating a leading BOM).

    Raises:
        IngestError: If the bytes are not valid UTF-8 (e.g. the old UTF-16
            format), which is treated as unrecognized/drifted input.
    """
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise IngestError(
            f"Summary file is not UTF-8 (2026 format expected): {exc}"
        ) from exc


def _find_header_index(lines: list[str]) -> int:
    """Return the index of the '#Contest ID' header line, or fail loud.

    Also fails loud on a HOLD placeholder or a missing/unknown 2026 format
    marker.
    """
    if not lines:
        raise IngestError("Summary file is empty.")

    first = lines[0].strip()
    if first.startswith(schema.HOLD_MARKER):
        raise HoldError("State has posted a HOLD placeholder, not real results.")
    if not first.startswith(schema.FORMAT_MARKER_PREFIX):
        raise IngestError(
            f"Missing 2026 format marker {schema.FORMAT_MARKER_PREFIX!r}; "
            f"first line was {first[:80]!r}"
        )

    header_index = next(
        (i for i, line in enumerate(lines) if line.startswith(schema.DATA_HEADER_PREFIX)),
        None,
    )
    if header_index is None:
        raise IngestError(
            f"No '{schema.DATA_HEADER_PREFIX}' header line found after the "
            "format marker."
        )
    return header_index


def read_summary_bytes(raw: bytes) -> tuple[list[str], list[dict[str, str]]]:
    """Parse raw 2026 summary bytes into (fieldnames, rows), schema-validated.

    Args:
        raw: The full file contents as bytes.

    Returns:
        (fieldnames, rows) where rows is a list of dicts keyed by column name.

    Raises:
        HoldError: If the file is a HOLD placeholder.
        IngestError: If the file is not the recognized 2026 format.
        schema.SchemaError: If the columns drift from the known schema.
    """
    text = decode_bytes(raw)
    # keepends=True preserves terminators so csv correctly parses any quoted
    # field that contains an embedded newline.
    lines = text.splitlines(keepends=True)
    header_index = _find_header_index(lines)

    header_line = lines[header_index]
    if schema.SUMMARY_DELIMITER not in header_line:
        raise IngestError(
            "2026 summary header is not tab-delimited (format drift); "
            f"header: {header_line[:80]!r}"
        )

    data_text = "".join(lines[header_index:])
    reader = csv.DictReader(io.StringIO(data_text), delimiter=schema.SUMMARY_DELIMITER)
    fieldnames = [name.strip() for name in (reader.fieldnames or [])]
    schema.validate_summary_columns(fieldnames)

    rows = list(reader)
    if not rows:
        raise IngestError("Summary file has a valid header but no data rows.")
    log.info("Ingest: parsed %d rows from 2026 summary.", len(rows))
    return fieldnames, rows


def read_summary_file(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Read a local 2026 summary file into (fieldnames, rows). See read_summary_bytes."""
    path = Path(path)
    if not path.is_file():
        raise IngestError(f"Summary file not found: {path}")
    return read_summary_bytes(path.read_bytes())
