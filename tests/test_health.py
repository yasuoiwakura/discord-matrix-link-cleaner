from __future__ import annotations

import json
import urllib.error
import urllib.request

from linkcleaner.health import HealthServer, HealthState


def _get(url: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")


def test_health_endpoints_reflect_readiness() -> None:
    state = HealthState({"discord": True, "matrix": False}, "test-version")
    server = HealthServer(state, "127.0.0.1", 0)
    port = server.start()
    base = f"http://127.0.0.1:{port}"
    try:
        assert _get(base + "/healthz") == (200, "ok\n")
        assert _get(base + "/readyz")[0] == 503

        state.set_ready("discord", True)
        assert _get(base + "/readyz") == (200, "ready\n")

        status_code, body = _get(base + "/status")
        assert status_code == 200
        payload = json.loads(body)
        assert payload["ready"] is True
        assert payload["version"] == "test-version"
        assert payload["platforms"]["discord"]["ready"] is True
        assert payload["platforms"]["matrix"]["enabled"] is False
    finally:
        server.stop()
