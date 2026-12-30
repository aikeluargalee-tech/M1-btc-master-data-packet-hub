"""Lightweight pure Python 3 stdlib local portal for M1: BTC Master Data Packet Hub.

Design rules:
- Pure Python 3.11+ standard library only (zero external dependencies).
- Strict loopback binding only (127.0.0.1, localhost, or ::1).
- Explicit static allowlist (blocks dotfiles, .git/, directory traversal, arbitrary files).
- CSRF token (X-Portal-Token) + Origin check + non-blocking single-flight rebuild lock.
- Fail-closed: validates newly built packets before overwriting out_path atomically.
- All emitted timestamps pinned strictly to UTC and SGT (UTC+8).
"""

from __future__ import annotations

import datetime as dt
import json
import secrets
import socket
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from btc_packet_hub.cli import validate_packet
from btc_packet_hub.fetcher import read_json_file, write_json_atomic
from btc_packet_hub.normalize import fetch_and_build
from btc_packet_hub.timefmt import UTC, to_display_dual, to_iso_sgt, to_iso_utc

_ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_ALLOWED_ORIGIN_PREFIXES = (
    "http://127.0.0.1",
    "http://localhost",
    "http://[::1]",
)


def _validate_loopback_host(host: str) -> str:
    norm = str(host or "").strip().lower()
    if norm not in _ALLOWED_HOSTS:
        raise ValueError(
            f"Refusing non-loopback host {host!r}; portal binds strictly to 127.0.0.1, localhost, or ::1"
        )
    return norm


def _is_allowed_origin(origin: str | None) -> bool:
    if origin is None or origin == "":
        return True
    norm = origin.strip().lower()
    for prefix in _ALLOWED_ORIGIN_PREFIXES:
        if norm == prefix or norm.startswith(prefix + ":"):
            return True
    return False


class PortalState:
    """Thread-safe runtime state for the local M1 portal."""

    def __init__(
        self,
        *,
        root_dir: Path,
        out_path: Path | None = None,
        builder: Callable[[Path], dict[str, Any]] | None = None,
    ) -> None:
        self.root_dir = root_dir.resolve()
        self.out_path = (out_path if out_path is not None else self.root_dir / "data" / "master_packet_v1.json").resolve()
        self.token = secrets.token_hex(16)
        self.lock = threading.Lock()
        self.building = False
        self.last_rebuild_utc: str | None = None
        self.last_rebuild_sgt: str | None = None
        self.last_elapsed_s: float | None = None
        self.last_error: str | None = None
        self.builder: Callable[[Path], dict[str, Any]] = (
            builder if builder is not None else lambda p: fetch_and_build(existing_out_path=p)
        )

    def packet_summary(self) -> dict[str, Any] | None:
        if not self.out_path.is_file():
            return None
        data, _ = read_json_file(self.out_path)
        if not isinstance(data, dict):
            return None
        return {
            "pack_no": data.get("pack_no"),
            "hub_status": data.get("hub_status"),
            "complete": data.get("complete"),
            "metrics": len(data.get("metrics_index") or {}),
            "generated_at_utc": data.get("generated_at_utc"),
            "generated_at_sgt": data.get("generated_at_sgt"),
            "generated_display": data.get("generated_display"),
        }

    def status_payload(self) -> dict[str, Any]:
        now = dt.datetime.now(UTC).timestamp()
        return {
            "portal": True,
            "mode": "local",
            "building": self.building,
            "token": self.token,
            "last_rebuild_utc": self.last_rebuild_utc,
            "last_rebuild_sgt": self.last_rebuild_sgt,
            "last_elapsed_s": self.last_elapsed_s,
            "last_error": self.last_error,
            "checked_utc": to_iso_utc(now),
            "checked_sgt": to_iso_sgt(now),
            "packet": self.packet_summary(),
        }


def _resolve_static(state: PortalState, raw_path: str) -> tuple[int, Path | None, str, bool]:
    """Return (status_code, file_path, content_type, no_store)."""
    decoded = urllib.parse.unquote(raw_path)
    if "\x00" in decoded or "\\" in decoded:
        return 403, None, "text/plain; charset=utf-8", True
    parts = [p for p in decoded.split("/") if p]
    if any(p == ".." or p.startswith(".") for p in parts):
        return 403, None, "text/plain; charset=utf-8", True

    if decoded in ("/", "/index.html"):
        return 200, state.root_dir / "index.html", "text/html; charset=utf-8", True
    if decoded == "/data/master_packet_v1.json":
        return 200, state.out_path, "application/json; charset=utf-8", True
    if decoded == "/data/history_1m.json":
        return 200, state.out_path.parent / "history_1m.json", "application/json; charset=utf-8", True
    if decoded == "/schema/master_packet_v1.schema.json":
        return 200, state.root_dir / "schema" / "master_packet_v1.schema.json", "application/json; charset=utf-8", False
    if decoded == "/README.md":
        return 200, state.root_dir / "README.md", "text/markdown; charset=utf-8", False
    if len(parts) == 2 and parts[0] == "docs" and parts[1].endswith(".md"):
        docs_root = (state.root_dir / "docs").resolve()
        candidate = (docs_root / parts[1]).resolve()
        if not candidate.is_relative_to(docs_root):
            return 403, None, "text/plain; charset=utf-8", True
        return 200, candidate, "text/markdown; charset=utf-8", False

    return 404, None, "text/plain; charset=utf-8", True


def _make_handler(state: PortalState) -> type[BaseHTTPRequestHandler]:
    class PortalHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_bytes(
            self,
            code: int,
            body: bytes,
            content_type: str,
            *,
            no_store: bool = True,
        ) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            if no_store:
                self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, code: int, payload: dict[str, Any], *, no_store: bool = True) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(code, raw, "application/json; charset=utf-8", no_store=no_store)

        def do_GET(self) -> None:  # noqa: N802
            path = urllib.parse.urlsplit(self.path).path
            if path == "/api/portal/status":
                self._send_json(200, state.status_payload(), no_store=True)
                return

            code, target, ctype, no_store = _resolve_static(state, path)
            if code != 200 or target is None:
                self._send_bytes(code, b"forbidden" if code == 403 else b"not found", "text/plain; charset=utf-8")
                return
            if not target.is_file():
                self._send_bytes(404, b"not found", "text/plain; charset=utf-8")
                return
            try:
                raw = target.read_bytes()
            except OSError:
                self._send_bytes(500, b"read error", "text/plain; charset=utf-8")
                return
            self._send_bytes(200, raw, ctype, no_store=no_store)

        def do_POST(self) -> None:  # noqa: N802
            path = urllib.parse.urlsplit(self.path).path
            if path != "/api/rebuild":
                self._send_json(404, {"ok": False, "error": "not_found"})
                return

            origin = self.headers.get("Origin")
            if not _is_allowed_origin(origin):
                self._send_json(403, {"ok": False, "error": "forbidden_origin"})
                return

            supplied = self.headers.get("X-Portal-Token") or ""
            if not supplied or not secrets.compare_digest(supplied, state.token):
                self._send_json(403, {"ok": False, "error": "forbidden"})
                return

            if not state.lock.acquire(blocking=False):
                self._send_json(409, {"ok": False, "error": "build_in_progress"})
                return

            state.building = True
            t0 = time.monotonic()
            try:
                packet = state.builder(state.out_path)
                if not isinstance(packet, dict):
                    state.last_error = "builder_returned_non_object"
                    self._send_json(500, {"ok": False, "error": "invalid_packet", "details": [state.last_error]})
                    return
                errs = validate_packet(packet)
                if errs:
                    state.last_error = f"validation_failed:{len(errs)}"
                    self._send_json(500, {"ok": False, "error": "validation_failed", "details": errs[:10]})
                    return
                write_json_atomic(state.out_path, packet)
                elapsed = round(time.monotonic() - t0, 2)
                done_ts = dt.datetime.now(UTC).timestamp()
                state.last_rebuild_utc = to_iso_utc(done_ts)
                state.last_rebuild_sgt = to_iso_sgt(done_ts)
                state.last_elapsed_s = elapsed
                state.last_error = None
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "pack_no": packet.get("pack_no"),
                        "hub_status": packet.get("hub_status"),
                        "complete": packet.get("complete"),
                        "metrics": len(packet.get("metrics_index") or {}),
                        "generated_at_utc": packet.get("generated_at_utc"),
                        "generated_at_sgt": packet.get("generated_at_sgt"),
                        "generated_display": packet.get("generated_display"),
                        "elapsed_s": elapsed,
                        "rebuilt_at_utc": state.last_rebuild_utc,
                        "rebuilt_at_sgt": state.last_rebuild_sgt,
                    },
                )
            except Exception as exc:
                state.last_error = f"{type(exc).__name__}: {exc}"
                self._send_json(500, {"ok": False, "error": "rebuild_failed", "detail": state.last_error})
            finally:
                state.building = False
                state.lock.release()

    return PortalHandler


class _LoopbackHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def create_portal_server(
    *,
    root_dir: Path,
    out_path: Path | None = None,
    host: str = "127.0.0.1",
    port: int = 8901,
    builder: Callable[[Path], dict[str, Any]] | None = None,
) -> ThreadingHTTPServer:
    safe_host = _validate_loopback_host(host)
    state = PortalState(root_dir=root_dir, out_path=out_path, builder=builder)
    handler = _make_handler(state)
    httpd = _LoopbackHTTPServer((safe_host, int(port)), handler)
    httpd.portal_state = state  # type: ignore[attr-defined]
    return httpd


def run_portal(
    *,
    root_dir: Path,
    out_path: Path | None = None,
    host: str = "127.0.0.1",
    port: int = 8901,
    open_browser: bool = True,
) -> int:
    httpd = create_portal_server(root_dir=root_dir, out_path=out_path, host=host, port=port)
    bind_host, bind_port = httpd.server_address[0], httpd.server_address[1]
    url_host = f"[{bind_host}]" if ":" in str(bind_host) else str(bind_host)
    url = f"http://{url_host}:{bind_port}/"
    started = to_display_dual(dt.datetime.now(UTC).timestamp())
    print(f"M1 Local Portal running at {url} | started {started} | Ctrl+C to stop", flush=True)
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nM1 Local Portal stopped.", flush=True)
    finally:
        httpd.server_close()
    return 0
