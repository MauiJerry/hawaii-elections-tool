"""
---
name: delivery
description: Broadcast delivery - copy datalink.csv (and charts) to the Tricaster watch folder and print the ODT report. Fail-loud.
version: 0.1
date: 2026-07-23
---

The last mile: get the built artifacts onto the on-air systems.

  * Tricaster copy - copy ``datalink.csv`` (and optionally the chart PNGs) to the
    Tricaster's DataLink watch folder over SMB, authenticating first if
    credentials are configured. This is what updates the live graphics.
  * Print - print the ODT results report via headless LibreOffice (the 2026
    field-validated path; Microsoft Word is not installed on the studio laptop).

FAIL-LOUD (per Jerry, 2026-07-23): when a Tricaster path is configured, a copy
failure raises ``DeliveryError`` rather than being silently skipped - a broken
on-air path must be noticed, not swallowed. Likewise a print failure when
ACTUALLY_PRINT is on. To run without the broadcast hardware (dev, or a night you
hand-copy), pass ``no_tricaster=True`` (CLI ``--no-tricaster``) or simply leave
TRICASTER_PATH unset, in which case the stage is skipped, not failed.

``runner`` (subprocess.run) and ``copier`` (shutil.copy2) are injectable so tests
exercise the logic without a real share or printer.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

# Default LibreOffice binary used for printing (override with SOFFICE_PATH).
DEFAULT_SOFFICE = r"C:\Program Files\LibreOffice\program\soffice.exe"

Runner = Callable[..., "subprocess.CompletedProcess"]
Copier = Callable[[str, str], object]


class DeliveryError(RuntimeError):
    """A configured broadcast-delivery step failed (copy or print). Fail loud."""


@dataclass
class DeliveryResult:
    """What the delivery stage did this cycle."""

    tricaster_copied: bool = False
    printed: bool = False
    skipped_reason: str = ""
    files_copied: list[Path] = field(default_factory=list)

    @property
    def note(self) -> str:
        if self.skipped_reason:
            return f"delivery skipped ({self.skipped_reason})"
        parts = []
        if self.tricaster_copied:
            parts.append(f"Tricaster copy ({len(self.files_copied)} file(s))")
        if self.printed:
            parts.append("printed")
        return "; ".join(parts) if parts else "nothing to deliver"


def _share_root(unc_path: str) -> str | None:
    r"""Return the ``\\host\share`` root of a UNC path, or None if not a UNC path."""
    if not unc_path.startswith("\\\\"):
        return None
    parts = unc_path.lstrip("\\").split("\\")
    if len(parts) < 2:
        return None
    return "\\\\" + parts[0] + "\\" + parts[1]


def _authenticate_share(cfg, dest: str, runner: Runner) -> None:
    """`net use` the share if credentials are configured. Fail loud on failure."""
    user = getattr(cfg, "tricaster_user", "") or ""
    pwd = getattr(cfg, "tricaster_password", "") or ""
    if not user:
        return  # already-mounted share or a local path - nothing to do
    root = _share_root(dest)
    if root is None:
        return  # not a UNC path (e.g. a local dir in tests) - no auth needed
    result = runner(
        ["net", "use", root, f"/user:{user}", pwd],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise DeliveryError(
            f"Could not authenticate to Tricaster share {root}: "
            f"{(result.stderr or '').strip() or result.returncode}"
        )


def _copy_files(sources: list[Path], dest_dir: Path, copier: Copier,
                out: list[Path]) -> None:
    if not dest_dir.exists():
        raise DeliveryError(f"Tricaster destination not reachable: {dest_dir}")
    for src in sources:
        target = dest_dir / src.name
        try:
            copier(str(src), str(target))
        except OSError as exc:
            raise DeliveryError(f"Failed to copy {src} to {target}: {exc}") from exc
        out.append(target)


def _print_report(cfg, report_path: Path, runner: Runner) -> None:
    """Print the ODT via headless LibreOffice. Fail loud on a non-zero exit."""
    soffice = getattr(cfg, "soffice_path", "") or DEFAULT_SOFFICE
    if not Path(soffice).is_file():
        raise DeliveryError(f"LibreOffice not found for printing: {soffice}")
    # Isolated profile is REQUIRED - a running LibreOffice GUI makes headless
    # print silently no-op otherwise (2026 field test finding).
    profile = (Path(cfg.output_folder) / "lo_profile").absolute().as_uri()
    printer = getattr(cfg, "printer_name", "") or ""
    cmd = [soffice, "--headless", f"-env:UserInstallation={profile}"]
    cmd += ["--pt", printer] if printer else ["-p"]  # named printer, else default
    cmd.append(str(report_path))
    result = runner(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise DeliveryError(
            f"Printing {report_path} failed: "
            f"{(result.stderr or '').strip() or result.returncode}"
        )


def deliver(
    cfg,
    *,
    datalink_path: Path | None,
    report_path: Path | None = None,
    charts_dir: Path | None = None,
    no_tricaster: bool = False,
    runner: Runner = subprocess.run,
    copier: Copier = shutil.copy2,
) -> DeliveryResult:
    """Copy artifacts to the Tricaster and print the report. FAIL-LOUD.

    Args:
        cfg: Config carrying tricaster_path / tricaster_charts_path /
            tricaster_user / tricaster_password / printer_name / actually_print /
            soffice_path / output_folder.
        datalink_path: The datalink.csv to copy (skipped if None).
        report_path: The ODT report to print (when actually_print).
        charts_dir: Directory of chart PNGs to copy (when tricaster_charts_path set).
        no_tricaster: Skip the whole broadcast-delivery stage (dev / manual copy).
        runner / copier: Injected for tests.

    Returns:
        DeliveryResult describing what was delivered or why it was skipped.

    Raises:
        DeliveryError: A configured step failed (unreachable share, copy error,
            auth failure, or print failure). Not raised when nothing is
            configured or no_tricaster is set - those are clean skips.
    """
    if no_tricaster:
        log.info("Delivery skipped (--no-tricaster).")
        return DeliveryResult(skipped_reason="--no-tricaster")

    result = DeliveryResult()

    # --- Tricaster copy (fail loud when a path is configured) ---
    tricaster_path = getattr(cfg, "tricaster_path", "") or ""
    if tricaster_path and datalink_path is not None:
        dest = Path(tricaster_path)
        _authenticate_share(cfg, tricaster_path, runner)
        _copy_files([Path(datalink_path)], dest, copier, result.files_copied)
        charts_path = getattr(cfg, "tricaster_charts_path", "") or ""
        if charts_path and charts_dir is not None:
            pngs = sorted(Path(charts_dir).glob("*.png"))
            if pngs:
                _copy_files(pngs, Path(charts_path), copier, result.files_copied)
        result.tricaster_copied = True
        log.info("Copied %d file(s) to the Tricaster.", len(result.files_copied))

    # --- Print (fail loud when ACTUALLY_PRINT is on) ---
    if getattr(cfg, "actually_print", False) and report_path is not None:
        _print_report(cfg, Path(report_path), runner)
        result.printed = True
        log.info("Printed %s.", report_path)

    if not result.tricaster_copied and not result.printed:
        result.skipped_reason = "nothing configured"
    return result
