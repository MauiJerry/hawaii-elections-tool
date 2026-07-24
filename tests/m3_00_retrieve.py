"""
---
name: m3_00_retrieve
description: Retriever - 200 returns bytes; 401 hard-fails; mid-upload/5xx are transient; injected requester (no network).
version: 0.1
date: 2026-07-09
---
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from hi2026.retrieve import (
    RetrieveError,
    TransientUnavailable,
    fetch_summary_bytes,
)


@dataclass
class FakeResp:
    status_code: int
    content: bytes = b""


def _requester(status: int, content: bytes = b""):
    def _get(url: str, timeout: float) -> FakeResp:
        return FakeResp(status_code=status, content=content)

    return _get


@pytest.mark.m3
def test_200_returns_content() -> None:
    body = b"#FormatVersion 1\n#Contest ID\tx\n"
    got = fetch_summary_bytes(
        "http://x", "u", "p", requester=_requester(200, body)
    )
    assert got == body


@pytest.mark.m3
def test_401_is_hard_failure() -> None:
    with pytest.raises(RetrieveError):
        fetch_summary_bytes("http://x", "u", "p", requester=_requester(401))


@pytest.mark.m3
@pytest.mark.parametrize("status", [403, 404, 429, 500, 502, 503, 504])
def test_transient_statuses(status: int) -> None:
    with pytest.raises(TransientUnavailable):
        fetch_summary_bytes("http://x", "u", "p", requester=_requester(status))


@pytest.mark.m3
def test_unexpected_status_is_hard_failure() -> None:
    with pytest.raises(RetrieveError):
        fetch_summary_bytes("http://x", "u", "p", requester=_requester(418))


@pytest.mark.m3
def test_transient_is_subclass_of_retrieve_error() -> None:
    # Callers may catch RetrieveError broadly; transient must still be caught.
    assert issubclass(TransientUnavailable, RetrieveError)
