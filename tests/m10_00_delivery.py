"""
---
name: m10_00_delivery
description: Broadcast delivery - Tricaster copy + print, fail-loud when configured, clean skip when not.
version: 0.1
date: 2026-07-23
---

Delivery is fail-loud (Jerry, 2026-07-23): a configured Tricaster path that is
unreachable, or a print that fails, raises DeliveryError rather than being
silently skipped. When nothing is configured, or --no-tricaster is set, it is a
clean skip. runner/copier are injected so these tests need no real share/printer.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from hi2026 import delivery
from hi2026.delivery import DeliveryError


@dataclass
class _Cfg:
    """Minimal duck-typed config for delivery (getattr-based)."""

    tricaster_path: str = ""
    tricaster_charts_path: str = ""
    tricaster_user: str = ""
    tricaster_password: str = ""
    printer_name: str = ""
    actually_print: bool = False
    soffice_path: str = ""
    output_folder: Path = Path(".")


@dataclass
class _FakeProc:
    returncode: int = 0
    stderr: str = ""


class _RunnerSpy:
    def __init__(self, returncode: int = 0) -> None:
        self.returncode = returncode
        self.calls: list[list[str]] = []

    def __call__(self, cmd, **kwargs) -> _FakeProc:
        self.calls.append(list(cmd))
        return _FakeProc(returncode=self.returncode)


def _datalink(tmp_path: Path) -> Path:
    f = tmp_path / "datalink.csv"
    f.write_text("Contest,Value\n", encoding="utf-8")
    return f


@pytest.mark.m10
def test_no_tricaster_skips(tmp_path: Path) -> None:
    result = delivery.deliver(
        _Cfg(tricaster_path=str(tmp_path)), datalink_path=_datalink(tmp_path),
        no_tricaster=True,
    )
    assert result.tricaster_copied is False
    assert "--no-tricaster" in result.skipped_reason


@pytest.mark.m10
def test_nothing_configured_is_clean_skip(tmp_path: Path) -> None:
    result = delivery.deliver(_Cfg(), datalink_path=_datalink(tmp_path))
    assert result.tricaster_copied is False and result.printed is False
    assert result.skipped_reason  # skipped, not raised


@pytest.mark.m10
def test_copies_datalink_to_local_dest(tmp_path: Path) -> None:
    dest = tmp_path / "watch"
    dest.mkdir()
    result = delivery.deliver(
        _Cfg(tricaster_path=str(dest)), datalink_path=_datalink(tmp_path),
    )
    assert result.tricaster_copied is True
    assert (dest / "datalink.csv").is_file()


@pytest.mark.m10
def test_copies_charts_when_configured(tmp_path: Path) -> None:
    dest = tmp_path / "watch"; dest.mkdir()
    cdest = tmp_path / "charts_dest"; cdest.mkdir()
    charts_src = tmp_path / "charts"; charts_src.mkdir()
    (charts_src / "a_pie.png").write_bytes(b"x")
    (charts_src / "b_bar.png").write_bytes(b"y")
    result = delivery.deliver(
        _Cfg(tricaster_path=str(dest), tricaster_charts_path=str(cdest)),
        datalink_path=_datalink(tmp_path), charts_dir=charts_src,
    )
    assert (cdest / "a_pie.png").is_file() and (cdest / "b_bar.png").is_file()
    assert len(result.files_copied) == 3  # datalink + 2 charts


@pytest.mark.m10
def test_unreachable_tricaster_fails_loud(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist"
    with pytest.raises(DeliveryError):
        delivery.deliver(
            _Cfg(tricaster_path=str(missing)), datalink_path=_datalink(tmp_path),
        )


@pytest.mark.m10
def test_auth_failure_fails_loud(tmp_path: Path) -> None:
    dest = tmp_path / "watch"; dest.mkdir()
    runner = _RunnerSpy(returncode=2)  # net use fails
    cfg = _Cfg(tricaster_path=r"\\host\share\watch", tricaster_user="u",
               tricaster_password="p")
    with pytest.raises(DeliveryError):
        delivery.deliver(cfg, datalink_path=_datalink(tmp_path), runner=runner)
    assert runner.calls and runner.calls[0][0] == "net"


@pytest.mark.m10
def test_print_builds_command_and_succeeds(tmp_path: Path) -> None:
    soffice = tmp_path / "soffice.exe"
    soffice.write_bytes(b"")  # just needs to exist
    report = tmp_path / "results_report.odt"
    report.write_bytes(b"odt")
    runner = _RunnerSpy(returncode=0)
    cfg = _Cfg(actually_print=True, printer_name="My Printer",
               soffice_path=str(soffice), output_folder=tmp_path)
    result = delivery.deliver(cfg, datalink_path=None, report_path=report, runner=runner)
    assert result.printed is True
    cmd = runner.calls[0]
    assert "--headless" in cmd and "--pt" in cmd and "My Printer" in cmd
    assert str(report) in cmd


@pytest.mark.m10
def test_print_failure_fails_loud(tmp_path: Path) -> None:
    soffice = tmp_path / "soffice.exe"; soffice.write_bytes(b"")
    report = tmp_path / "r.odt"; report.write_bytes(b"odt")
    runner = _RunnerSpy(returncode=1)  # print fails
    cfg = _Cfg(actually_print=True, soffice_path=str(soffice), output_folder=tmp_path)
    with pytest.raises(DeliveryError):
        delivery.deliver(cfg, datalink_path=None, report_path=report, runner=runner)


@pytest.mark.m10
def test_print_missing_soffice_fails_loud(tmp_path: Path) -> None:
    report = tmp_path / "r.odt"; report.write_bytes(b"odt")
    cfg = _Cfg(actually_print=True, soffice_path=str(tmp_path / "nope.exe"),
               output_folder=tmp_path)
    with pytest.raises(DeliveryError):
        delivery.deliver(cfg, datalink_path=None, report_path=report)
