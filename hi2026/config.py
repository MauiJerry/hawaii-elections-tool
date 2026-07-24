"""
---
name: config
description: Load non-secret runtime config (config.env) overlaid with credentials (secrets.local.env).
version: 0.1
date: 2026-07-09
---

Two-file config, single source of truth:
  * config.env         - tracked, non-secret runtime flags and URLs.
  * secrets.local.env  - gitignored, credentials only, at the repo root.

secrets.local.env is located by searching upward from this file, so the tool
works whether launched from 2026_code/ or the repo root.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

log = logging.getLogger(__name__)

SECRETS_FILENAME = "secrets.local.env"  # gitignored credentials file (searched upward)
CONFIG_FILENAME = "config.env"          # tracked non-secret runtime config


class ConfigError(RuntimeError):
    """Raised when required configuration or secrets are missing."""


def _find_upward(filename: str, start: Path) -> Path | None:
    """Return the first ``filename`` found in start or any parent, else None."""
    for folder in [start, *start.parents]:
        candidate = folder / filename
        if candidate.is_file():
            return candidate
    return None


def _as_bool(value: str | None) -> bool:
    """Interpret a config string as bool. Only 'TRUE' (any case) is True."""
    return (value or "").strip().upper() == "TRUE"


@dataclass
class Config:
    """Resolved runtime configuration plus credentials."""

    summary_url: str
    media_base_url: str
    election_type: str
    username: str
    password: str
    datalink_folder: Path
    printer_name: str
    sleep_minutes: int
    one_shot: bool
    wait_for_real: bool
    actually_print: bool
    output_folder: Path = Path("./output")
    # PDF fallback + extras (the State's txt feed shipped all-zero in 2026 test).
    results_pdf_url: str = ""
    media_url: str = ""
    use_pdf_fallback: bool = True
    generate_charts: bool = True
    chart_background: str = ""
    download_folder: Path = Path("./download")
    # Broadcast delivery (Tricaster copy + print). Connection details are
    # site-identifying, so they live in secrets.local.env, not committed config.
    tricaster_path: str = ""
    tricaster_charts_path: str = ""
    tricaster_user: str = ""
    tricaster_password: str = ""
    soffice_path: str = ""


def load_config(
    config_path: Path | None = None, *, require_secrets: bool = True
) -> Config:
    """Load and validate configuration from config.env + secrets.local.env.

    Args:
        config_path: Explicit path to config.env. Defaults to the config.env
            next to the hi2026 package (i.e. 2026_code/config.env).
        require_secrets: When True (live runs), missing credentials fail loud.
            When False (offline dry-run against a local file), credentials and
            the download URL are optional and default to empty.

    Returns:
        A fully populated Config.

    Raises:
        ConfigError: If config.env is missing, ELECTION_TYPE is invalid, or -
            when require_secrets is True - credentials / URL are absent. Fail
            loud: a half-configured live run would hit the wrong endpoint or
            auth-fail.
    """
    pkg_dir = Path(__file__).resolve().parent
    if config_path is None:
        config_path = pkg_dir.parent / CONFIG_FILENAME
    if not config_path.is_file():
        raise ConfigError(f"Config file not found: {config_path}")

    secrets_path = _find_upward(SECRETS_FILENAME, pkg_dir)
    if secrets_path is None and require_secrets:
        raise ConfigError(
            f"{SECRETS_FILENAME} not found in {pkg_dir} or any parent. "
            "Create it at the repo root with STATE_MEDIA_LOGIN / "
            "STATE_MEDIA_PASSWORD (see secrets.local.env)."
        )

    cfg = dotenv_values(config_path)
    secrets = dotenv_values(secrets_path) if secrets_path else {}
    log.info("Loaded config from %s and secrets from %s", config_path, secrets_path)

    username = (secrets.get("STATE_MEDIA_LOGIN") or "").strip()
    password = secrets.get("STATE_MEDIA_PASSWORD") or ""
    if require_secrets and (not username or not password):
        raise ConfigError(
            f"STATE_MEDIA_LOGIN / STATE_MEDIA_PASSWORD missing from {secrets_path}"
        )

    summary_url = (cfg.get("SUMMARY_URL") or "").strip()
    if require_secrets and not summary_url:
        raise ConfigError(f"SUMMARY_URL missing from {config_path}")

    election_type = (cfg.get("ELECTION_TYPE") or "").strip().lower()
    if election_type not in ("primary", "general"):
        raise ConfigError(
            f"ELECTION_TYPE must be 'primary' or 'general', got {election_type!r}"
        )

    try:
        sleep_minutes = int(cfg.get("SLEEP_MINUTES") or "10")
    except ValueError as exc:
        raise ConfigError(f"SLEEP_MINUTES must be an integer: {exc}") from exc

    # PDF fallback / charts default ON; only ACTUALLY_PRINT-style flags default off.
    use_pdf_fallback = _as_bool(cfg.get("USE_PDF_FALLBACK")) if cfg.get(
        "USE_PDF_FALLBACK") is not None else True
    generate_charts = _as_bool(cfg.get("GENERATE_CHARTS")) if cfg.get(
        "GENERATE_CHARTS") is not None else True

    return Config(
        summary_url=summary_url,
        media_base_url=(cfg.get("STATE_MEDIA_BASE_URL") or "").strip(),
        election_type=election_type,
        username=username,
        password=password,
        datalink_folder=Path(cfg.get("DATALINK_FOLDER") or "./datalink"),
        output_folder=Path(cfg.get("OUTPUT_FOLDER") or "./output"),
        printer_name=(cfg.get("PRINTER_NAME") or "").strip(),
        sleep_minutes=sleep_minutes,
        one_shot=_as_bool(cfg.get("ONE_SHOT")),
        wait_for_real=_as_bool(cfg.get("WAIT_FOR_REAL")),
        actually_print=_as_bool(cfg.get("ACTUALLY_PRINT")),
        results_pdf_url=(cfg.get("RESULTS_PDF_URL") or "").strip(),
        media_url=(cfg.get("MEDIA_URL") or "").strip(),
        use_pdf_fallback=use_pdf_fallback,
        generate_charts=generate_charts,
        chart_background=(cfg.get("CHART_BACKGROUND") or "").strip(),
        download_folder=Path(cfg.get("DOWNLOAD_FOLDER") or "./download"),
        # Delivery connection details prefer secrets.local.env (site-identifying),
        # falling back to config.env if set there.
        tricaster_path=(secrets.get("TRICASTER_PATH") or cfg.get("TRICASTER_PATH") or "").strip(),
        tricaster_charts_path=(secrets.get("TRICASTER_CHARTS_PATH") or cfg.get("TRICASTER_CHARTS_PATH") or "").strip(),
        tricaster_user=(secrets.get("TRICASTER_USER") or cfg.get("TRICASTER_USER") or "").strip(),
        tricaster_password=(secrets.get("TRICASTER_PWD") or cfg.get("TRICASTER_PWD") or ""),
        soffice_path=(secrets.get("SOFFICE_PATH") or cfg.get("SOFFICE_PATH") or "").strip(),
    )
