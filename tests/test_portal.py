"""Automated tests for M1 loopback-only local portal (src/btc_packet_hub/portal.py)."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from btc_packet_hub.normalize import build_master_packet
from btc_packet_hub.portal import create_portal_server


def _sample_packet(pack_no: int = 1) -> dict:
    return build_master_packet(
        binance_raw={},
        spot_venues_raw={},
        okx_raw={},
        deribit_raw={},
        network_raw={},
        onchain_macro_raw={},
        news_raw={},
        now_ts=1798334400.0 + pack_no,
        pack_no=pack_no,
    )


def _req(url: str, *, method: str = "GET", headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
    r = urllib.request.Request(url, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(r, timeout=5) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()


def _start(root: Path, out_path: Path, builder=None):
    httpd = create_portal_server(root_dir=root, out_path=out_path, host="127.0.0.1", port=0, builder=builder)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    return httpd, t, base


def _seed_root(tmp_path: Path) -> tuple[Path, Path]:
    (tmp_path / "index.html").write_text("<html><body>M1 Portal</body></html>", encoding="utf-8")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    out_path = data_dir / "master_packet_v1.json"
    out_path.write_text(json.dumps(_sample_packet(1)), encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("secret", encoding="utf-8")
    return tmp_path, out_path


def test_portal_rejects_non_loopback_host(tmp_path: Path) -> None:
    root, out_path = _seed_root(tmp_path)
    with pytest.raises(ValueError):
        create_portal_server(root_dir=root, out_path=out_path, host="0.0.0.0", port=0)


def test_portal_rejects_port_collision(tmp_path: Path) -> None:
    root, out_path = _seed_root(tmp_path)
    first = create_portal_server(root_dir=root, out_path=out_path, host="127.0.0.1", port=0)
    try:
        used_port = first.server_address[1]
        with pytest.raises(OSError):
            create_portal_server(root_dir=root, out_path=out_path, host="127.0.0.1", port=used_port)
    finally:
        first.server_close()


def test_portal_static_routes_and_security(tmp_path: Path) -> None:
    root, out_path = _seed_root(tmp_path)
    httpd, _, base = _start(root, out_path)
    try:
        st, hdrs, body = _req(f"{base}/")
        assert st == 200 and b"M1 Portal" in body
        assert "no-store" in hdrs.get("cache-control", "")

        st, hdrs, body = _req(f"{base}/data/master_packet_v1.json")
        assert st == 200 and json.loads(body)["pack_no"] == 1
        assert "no-store" in hdrs.get("cache-control", "")

        st, _, _ = _req(f"{base}/.git/config")
        assert st in (403, 404)

        st, _, _ = _req(f"{base}/../pyproject.toml")
        assert st in (403, 404)
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_portal_rebuild_csrf_and_success(tmp_path: Path) -> None:
    root, out_path = _seed_root(tmp_path)
    httpd, _, base = _start(root, out_path, builder=lambda _p: _sample_packet(2))
    try:
        st, _, body = _req(f"{base}/api/portal/status")
        assert st == 200
        status = json.loads(body)
        assert status["portal"] is True and status["token"]
        token = status["token"]

        # Missing token -> 403
        st, _, _ = _req(f"{base}/api/rebuild", method="POST")
        assert st == 403

        # Wrong origin -> 403
        st, _, _ = _req(
            f"{base}/api/rebuild",
            method="POST",
            headers={"X-Portal-Token": token, "Origin": "https://evil.example"},
        )
        assert st == 403

        # Valid token + loopback origin -> 200
        st, _, body = _req(
            f"{base}/api/rebuild",
            method="POST",
            headers={"X-Portal-Token": token, "Origin": base},
        )
        assert st == 200
        res = json.loads(body)
        assert res["ok"] is True and res["pack_no"] == 2
        assert json.loads(out_path.read_text(encoding="utf-8"))["pack_no"] == 2
        assert res["rebuilt_at_utc"].endswith("Z")
        assert res["rebuilt_at_sgt"].endswith("+08:00")
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_portal_single_flight_returns_409(tmp_path: Path) -> None:
    root, out_path = _seed_root(tmp_path)
    started = threading.Event()
    release = threading.Event()

    def slow_builder(_p: Path) -> dict:
        started.set()
        release.wait(timeout=5)
        return _sample_packet(3)

    httpd, _, base = _start(root, out_path, builder=slow_builder)
    try:
        _, _, body = _req(f"{base}/api/portal/status")
        token = json.loads(body)["token"]
        first_result: list[int] = []

        def run_first() -> None:
            code, _, _ = _req(f"{base}/api/rebuild", method="POST", headers={"X-Portal-Token": token})
            first_result.append(code)

        th = threading.Thread(target=run_first, daemon=True)
        th.start()
        assert started.wait(timeout=3)

        st2, _, body2 = _req(f"{base}/api/rebuild", method="POST", headers={"X-Portal-Token": token})
        assert st2 == 409
        assert json.loads(body2)["error"] == "build_in_progress"

        release.set()
        th.join(timeout=5)
        assert first_result == [200]
    finally:
        release.set()
        httpd.shutdown()
        httpd.server_close()


def test_portal_invalid_packet_fails_closed(tmp_path: Path) -> None:
    root, out_path = _seed_root(tmp_path)
    original_raw = out_path.read_text(encoding="utf-8")
    httpd, _, base = _start(root, out_path, builder=lambda _p: {"schema_name": "wrong"})
    try:
        _, _, body = _req(f"{base}/api/portal/status")
        token = json.loads(body)["token"]
        st, _, body = _req(f"{base}/api/rebuild", method="POST", headers={"X-Portal-Token": token})
        assert st == 500
        assert json.loads(body)["ok"] is False
        assert out_path.read_text(encoding="utf-8") == original_raw
    finally:
        httpd.shutdown()
        httpd.server_close()
