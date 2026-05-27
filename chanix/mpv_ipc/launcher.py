from __future__ import annotations

import shutil
import subprocess
import time
import os
from collections.abc import Sequence
from pathlib import Path

# Args tuned for live IPTV: keep cache small enough that channel-switch latency
# is short, but large enough to absorb provider hiccups; never pause on underrun.
DEFAULT_ARGS: tuple[str, ...] = (
    "--idle=yes",
    "--force-window=yes",
    "--cache=yes",
    "--cache-secs=10",
    "--demuxer-readahead-secs=5",
    "--cache-pause=no",
    "--hwdec=auto-safe",
    "--keep-open=no",
    "--loop-playlist=inf",
    "--no-auto-window-resize",
    "--terminal=no",
)


class MpvNotFound(FileNotFoundError):
    pass


class MpvLauncher:
    """Spawns and supervises a single mpv process listening on a Unix socket."""

    def __init__(
        self,
        socket_path: Path | str = "/tmp/iptv-mpv.sock",
        *,
        extra_args: Sequence[str] = (),
        mpv_path: str | None = None,
    ) -> None:
        self.socket_path = Path(socket_path)
        self.extra_args = tuple(extra_args)
        self._mpv_path = mpv_path
        self.process: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        bin_path = self._mpv_path or shutil.which("mpv")
        if bin_path is None:
            raise MpvNotFound("mpv not found on PATH")
        if self.socket_path.exists():
            self.socket_path.unlink()
        cmd = [
            bin_path,
            f"--input-ipc-server={self.socket_path}",
            *DEFAULT_ARGS,
            *self.extra_args,
        ]
        self.process = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=_external_process_env(),
        )

    def wait_ready(self, timeout: float = 5.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.socket_path.exists():
                return
            if not self.is_alive():
                raise RuntimeError("mpv exited before opening IPC socket")
            time.sleep(0.05)
        raise TimeoutError(
            f"mpv socket {self.socket_path} did not appear within {timeout}s"
        )

    def is_alive(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def stop(self, timeout: float = 2.0) -> None:
        if self.process is None:
            return
        try:
            self.process.terminate()
            self.process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        finally:
            self.process = None
            if self.socket_path.exists():
                try:
                    self.socket_path.unlink()
                except OSError:
                    pass

    def __enter__(self) -> MpvLauncher:
        self.start()
        self.wait_ready()
        return self

    def __exit__(self, *exc: object) -> None:
        self.stop()


def _external_process_env() -> dict[str, str]:
    """Return an environment safe for launching host binaries.

    PyInstaller/AppImage builds can modify LD_LIBRARY_PATH so bundled Qt/Python
    libraries are found. External host programs like mpv should not inherit that
    library path, or they may load incompatible bundled libraries.
    """
    env = dict(os.environ)
    original_ld_library_path = env.pop("LD_LIBRARY_PATH_ORIG", None)
    if original_ld_library_path:
        env["LD_LIBRARY_PATH"] = original_ld_library_path
    else:
        env.pop("LD_LIBRARY_PATH", None)
    return env
