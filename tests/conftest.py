"""
---
name: conftest
description: Shared pytest fixtures - the real 2026 State summary sample used as the test corpus.
version: 0.2
date: 2026-07-09
---

Fail-loud discipline (see rules/pytest_fail_loud.md): fixtures that load
required assets use pytest.fail, never pytest.skip.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
PROJECT_DIR = TESTS_DIR.parent
FIXTURES_DIR = TESTS_DIR / "fixtures"

# Make the hi2026 package importable when running pytest from 2026_code/.
sys.path.insert(0, str(PROJECT_DIR))


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    if not FIXTURES_DIR.is_dir():
        pytest.fail(f"Required fixtures directory not found: {FIXTURES_DIR}")
    return FIXTURES_DIR


@pytest.fixture(scope="session")
def primary_2026_raw(fixtures_dir: Path) -> Path:
    """Real 2026 primary Statewide Summary (tab-delimited, #FormatVersion 1)."""
    path = fixtures_dir / "primary_2026_summary.raw.txt"
    if not path.is_file():
        pytest.fail(f"Missing real 2026 primary sample: {path}")
    return path


@pytest.fixture(scope="session")
def statewide_results_pdf(fixtures_dir: Path) -> Path:
    """Real 2026 primary Statewide media-results SUMMARY PDF (with test votes)."""
    path = fixtures_dir / "statewide_2026_primary.results.pdf"
    if not path.is_file():
        pytest.fail(f"Missing statewide results PDF fixture: {path}")
    return path


@pytest.fixture(scope="session")
def maui_selection_path() -> Path:
    """The committed Maui contest-of-interest selection file."""
    path = PROJECT_DIR / "data" / "maui_contest_ids.csv"
    if not path.is_file():
        pytest.fail(f"Missing Maui contest selection: {path}")
    return path
