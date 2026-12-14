"""Small HTTP health endpoint used by Docker, Kubernetes and Compose."""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

LOGGER = logging.getLogger(__name__)


class HealthState:
    """Thread-safe readiness state for all enabled platform adapters."""

    def __init__(self, enabled_platforms: Mapping[str, bool], version: str) -> None:
        self._lock = threading.Lock()
        self._platforms = {name: bool(enabled) for name, enabled in enabled_platforms.items()}
        self._ready = {name: False for name, enabled in self._platforms.items() if enabled}
        self._shutting_down = False
        self._started_monotonic = time.monotonic()
        self._started_at = datetime.now(UTC).isoformat()
        self._version = version

    def set_ready(self, platform: str, ready: bool) -> None:
        with self._lock:
            if platform in self._ready:
                self._ready[platform] = ready

    def set_shutting_down(self) -> None:
        with self._lock:
            self._shutting_down = True

    @property
    def ready(self) -> bool:
        with self._lock:
            if self._shutting_down:
                return False
            enabled = [name for name, value in self._platforms.items() if value]
            return bool(enabled) and all(self._ready.get(name, False) for name in enabled)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            enabled = [name for name, value in self._platforms.items() if value]
            ready = (
                not self._shutting_down
                and bool(enabled)
                and all(self._ready.get(name, False) for name in enabled)
            )
            if self._shutting_down:
                status = "shutting_down"
            elif ready:
                status = "ready"
            else:
                status = "starting"

            return {
                "status": status,
                "ready": ready,
                "version": self._version,
                "started_at": self._started_at,
                "uptime_seconds": round(time.monotonic() - self._started_monotonic, 3),
                "platforms": {
                    name: {"enabled": enabled_value, "ready": self._ready.get(name, False)}
                    for name, enabled_value in self._platforms.items()
                },
            }


class _HealthHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], state: HealthState) -> None:
        self.state = state
        super().__init__(address, _HealthRequestHandler)


class _HealthRequestHandler(BaseHTTPRequestHandler):
    server: _HealthHTTPServer
    server_version = "youtube-cleaner-health/1"
    sys_version = ""

    def do_GET(self) -> None:  # noqa: N802 - required by BaseHTTPRequestHandler
        path = urlsplit(self.path).path

        if path == "/healthz":
            self._send(200, b"ok\n", "text/plain; charset=utf-8")
            return
        if path == "/readyz":
            if self.server.state.ready:
                self._send(200, b"ready\n", "text/plain; charset=utf-8")
            else:
                self._send(503, b"not ready\n", "text/plain; charset=utf-8")
            return
        if path == "/status":
            body = json.dumps(self.server.state.snapshot(), sort_keys=True).encode("utf-8")
            self._send(200, body + b"\n", "application/json; charset=utf-8")
            return

        self._send(404, b"not found\n", "text/plain; charset=utf-8")

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        try:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        LOGGER.debug("health server: " + format, *args)


class HealthServer:
    """Run the health endpoint in a background daemon thread."""

    def __init__(self, state: HealthState, host: str, port: int) -> None:
        self._state = state
        self._host = host
        self._port = port
        self._server: _HealthHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def bound_port(self) -> int:
        if self._server is None:
            return self._port
        return int(self._server.server_address[1])

    def start(self) -> int:
        self._server = _HealthHTTPServer((self._host, self._port), self._state)
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="health-server",
            daemon=True,
        )
        self._thread.start()
        return self.bound_port

    def stop(self) -> None:
        server, thread = self._server, self._thread
        self._server, self._thread = None, None
        if server is None:
            return
        server.shutdown()
        server.server_close()
        if thread is not None:
            thread.join(timeout=5)
