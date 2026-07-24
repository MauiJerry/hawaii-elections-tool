"""
---
name: retrieve
description: Download the State summary file over HTTP basic auth; treat mid-upload unavailability as transient.
version: 0.1
date: 2026-07-09
---

Ports the download half of the 2024 retrieveStateSummary.py, minus the
Last-Modified logic (that unreliable signal caused the 2024 false-reprint bug;
"is this new?" is now decided from parsed content - see detect.py).

The media-results page warns that files are "temporarily inaccessible while we
are uploading new files"; such responses raise TransientUnavailable so the
caller can wait and retry rather than crash.

``requests`` is imported lazily inside the default requester so this module (and
the tests that inject a fake requester) do not require it to be installed.
"""

from __future__ import annotations

import logging
from typing import Callable, Protocol

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 30.0
# Statuses that mean "try again shortly", not "give up" - includes the 403/404
# seen while the State swaps files, plus the usual 5xx.
TRANSIENT_STATUS = frozenset({403, 404, 408, 425, 429, 500, 502, 503, 504})


class RetrieveError(RuntimeError):
    """Hard failure downloading the summary (auth, unexpected status, network)."""


class TransientUnavailable(RetrieveError):
    """Summary momentarily unavailable (e.g. State mid-upload). Safe to retry."""


class _Response(Protocol):
    status_code: int
    content: bytes


# A requester takes (url, timeout) and returns something with status_code + content.
Requester = Callable[[str, float], "_Response"]


def _default_requester(username: str, password: str) -> Requester:
    """Build a requester backed by requests + HTTP basic auth (lazy import)."""

    import requests
    from requests.auth import HTTPBasicAuth

    auth = HTTPBasicAuth(username, password)

    def _get(url: str, timeout: float) -> "_Response":
        try:
            return requests.get(url, auth=auth, timeout=timeout)
        except requests.RequestException as exc:
            raise RetrieveError(f"Network error fetching {url}: {exc}") from exc

    return _get


def fetch_summary_bytes(
    url: str,
    username: str,
    password: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    requester: Requester | None = None,
) -> bytes:
    """Download the summary file and return its raw bytes.

    Args:
        url: Full URL of the Statewide Summary text file.
        username: Media-results login.
        password: Media-results password.
        timeout: Per-request timeout in seconds.
        requester: Optional injected requester (for tests). Defaults to a
            requests-backed basic-auth GET.

    Returns:
        The response body as bytes (hand off to ingest.read_summary_bytes).

    Raises:
        TransientUnavailable: On a retryable status (mid-upload / 5xx).
        RetrieveError: On auth failure, an unexpected status, or a network error.
    """
    if requester is None:
        requester = _default_requester(username, password)

    resp = requester(url, timeout)
    status = resp.status_code

    if status == 200:
        log.info("Downloaded summary from %s (%d bytes)", url, len(resp.content))
        return resp.content
    if status == 401:
        raise RetrieveError(f"Authentication failed (HTTP 401) for {url}")
    if status in TRANSIENT_STATUS:
        raise TransientUnavailable(
            f"Summary temporarily unavailable (HTTP {status}) - retry later."
        )
    raise RetrieveError(f"Unexpected status {status} downloading {url}")
