from __future__ import annotations

import json
import socket
import threading
from collections.abc import Callable
from pathlib import Path
from queue import Empty, Queue
from typing import Any


class MpvIpcError(RuntimeError):
    pass


EventHandler = Callable[[dict[str, Any]], None]


class MpvIpcClient:
    """Thread-safe JSON IPC client for an mpv sidecar.

    mpv's IPC protocol: newline-delimited JSON over a Unix socket.
    Outgoing commands carry a `request_id`; responses correlate by id.
    Server-initiated messages (events, property changes) have an `event` field.
    """

    def __init__(self, socket_path: Path | str) -> None:
        self.socket_path = Path(socket_path)
        self._sock: socket.socket | None = None
        self._next_id = 1
        self._send_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._pending: dict[int, Queue[dict[str, Any]]] = {}
        self._reader: threading.Thread | None = None
        self._stop = threading.Event()
        self._event_handlers: list[EventHandler] = []

    def connect(self) -> None:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(str(self.socket_path))
        self._sock = s
        self._reader = threading.Thread(
            target=self._read_loop, name="mpv-ipc-reader", daemon=True
        )
        self._reader.start()

    def close(self) -> None:
        self._stop.set()
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        # release any waiters
        with self._state_lock:
            pending = list(self._pending.values())
            self._pending.clear()
        for q in pending:
            try:
                q.put_nowait({"error": "connection closed"})
            except Exception:
                pass

    def add_event_handler(self, handler: EventHandler) -> None:
        self._event_handlers.append(handler)

    def command(self, *args: Any, timeout: float = 5.0) -> Any:
        if self._sock is None:
            raise MpvIpcError("not connected")
        with self._state_lock:
            req_id = self._next_id
            self._next_id += 1
            q: Queue[dict[str, Any]] = Queue(maxsize=1)
            self._pending[req_id] = q
        payload = (
            json.dumps({"command": list(args), "request_id": req_id}).encode()
            + b"\n"
        )
        try:
            with self._send_lock:
                self._sock.sendall(payload)
        except OSError as e:
            with self._state_lock:
                self._pending.pop(req_id, None)
            raise MpvIpcError(f"send failed: {e}") from e

        try:
            resp = q.get(timeout=timeout)
        except Empty:
            with self._state_lock:
                self._pending.pop(req_id, None)
            raise MpvIpcError(f"command {args!r} timed out") from None

        err = resp.get("error")
        if err not in (None, "success"):
            raise MpvIpcError(f"mpv returned error {err!r}: {resp}")
        return resp.get("data")

    # ---- convenience wrappers ----------------------------------------

    def loadfile(self, url: str, mode: str = "replace") -> None:
        self.command("loadfile", url, mode)

    def set_pause(self, paused: bool) -> None:
        self.command("set_property", "pause", paused)

    def set_property(self, name: str, value: Any) -> None:
        self.command("set_property", name, value)

    def show_text(self, text: str, duration_ms: int = 5000) -> None:
        self.command("show-text", text, duration_ms)

    def get_property(self, name: str) -> Any:
        return self.command("get_property", name)

    def observe_property(self, prop_id: int, name: str) -> None:
        self.command("observe_property", prop_id, name)

    def quit(self) -> None:
        try:
            self.command("quit", timeout=1.0)
        except MpvIpcError:
            pass

    # ---- internals ---------------------------------------------------

    def _read_loop(self) -> None:
        sock = self._sock
        if sock is None:
            return
        buf = b""
        while not self._stop.is_set():
            try:
                chunk = sock.recv(4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, _, buf = buf.partition(b"\n")
                if not line:
                    continue
                try:
                    msg = json.loads(line.decode("utf-8", errors="replace"))
                except json.JSONDecodeError:
                    continue
                if not isinstance(msg, dict):
                    continue
                self._dispatch(msg)
        # connection closed: release any waiters
        with self._state_lock:
            pending = list(self._pending.values())
            self._pending.clear()
        for q in pending:
            try:
                q.put_nowait({"error": "connection closed"})
            except Exception:
                pass

    def _dispatch(self, msg: dict[str, Any]) -> None:
        if "request_id" in msg:
            with self._state_lock:
                q = self._pending.pop(int(msg["request_id"]), None)
            if q is not None:
                try:
                    q.put_nowait(msg)
                except Exception:
                    pass
        elif "event" in msg:
            for h in self._event_handlers:
                try:
                    h(msg)
                except Exception:
                    pass

    def __enter__(self) -> MpvIpcClient:
        self.connect()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
