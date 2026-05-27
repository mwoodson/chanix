"""End-to-end test for the mpv IPC layer.

Spawns a real mpv process in headless mode (no video, no audio, no window)
and exercises the IPC client. Skipped if mpv is not on PATH.
"""

from __future__ import annotations

import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

import pytest

if shutil.which("mpv") is None:
    pytest.skip("mpv not on PATH", allow_module_level=True)

from chanix.mpv_ipc.client import MpvIpcClient
from chanix.mpv_ipc.launcher import MpvLauncher


HEADLESS_ARGS = (
    "--vo=null",
    "--ao=null",
    "--no-video",
    "--no-audio",
    "--force-window=no",
)


@pytest.fixture
def launcher(tmp_path: Path):  # type: ignore[no-untyped-def]
    sock = tmp_path / "mpv.sock"
    launch = MpvLauncher(socket_path=sock, extra_args=HEADLESS_ARGS)
    launch.start()
    try:
        launch.wait_ready(timeout=5.0)
        yield launch
    finally:
        launch.stop()


def test_socket_appears_and_we_can_query_idle(launcher: MpvLauncher) -> None:
    with MpvIpcClient(launcher.socket_path) as ipc:
        assert ipc.get_property("idle-active") is True


def test_get_mpv_version_returns_string(launcher: MpvLauncher) -> None:
    with MpvIpcClient(launcher.socket_path) as ipc:
        version = ipc.get_property("mpv-version")
        assert isinstance(version, str)
        assert version.startswith("mpv")


def test_property_observation_emits_event(launcher: MpvLauncher) -> None:
    events: list[dict[str, Any]] = []

    with MpvIpcClient(launcher.socket_path) as ipc:
        ipc.add_event_handler(lambda m: events.append(m))
        ipc.observe_property(1, "pause")
        ipc.set_pause(True)
        ipc.set_pause(False)
        # give the reader thread a moment to flush events
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            if any(e.get("event") == "property-change" for e in events):
                break
            time.sleep(0.05)

    assert any(e.get("event") == "property-change" for e in events), \
        f"no property-change event received; events={events}"


def test_quit_command_makes_mpv_exit(tmp_path: Path) -> None:
    sock = tmp_path / "mpv-quit.sock"
    launch = MpvLauncher(socket_path=sock, extra_args=HEADLESS_ARGS)
    launch.start()
    try:
        launch.wait_ready(timeout=5.0)
        with MpvIpcClient(sock) as ipc:
            ipc.quit()
        # mpv should exit on its own
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and launch.is_alive():
            time.sleep(0.05)
        assert not launch.is_alive(), "mpv did not exit after quit command"
    finally:
        launch.stop()
