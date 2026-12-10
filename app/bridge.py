"""PC ↔ 확장 로컬 브리지 (127.0.0.1).

PC(WonyAutoRunner)가 서버를 열고, 브라우저 확장(WonyAutoExtension)이 길게 기다리며 명령을 받아간다.

    확장 → GET  /api/bridge/next?wait=25   (명령 받기, 없으면 기다림)
    확장 → POST /api/bridge/result         (실행 결과·다운로드 파일 보고)
    확장 → POST /api/bridge/log            (진행 로그)
    확장 → POST /api/bridge/hello          (연결 인사)
    아무나 → GET /api/bridge/ping          (상태 확인, 대시보드/옵션 화면)

보안: 127.0.0.1 에만 열고, Origin 이 chrome-extension:// 인 요청(또는 Origin 없는 로컬 요청)만 받는다.
"""

from __future__ import annotations

import json
import queue
import secrets
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import urlparse

from .util import LOG, iso

DEFAULT_BRIDGE_PORT = 17891
MAX_BODY = 2 * 1024 * 1024


class BridgeServer:
    def __init__(self, port: int = DEFAULT_BRIDGE_PORT, host: str = "127.0.0.1") -> None:
        self.host = host
        self.port = int(port or DEFAULT_BRIDGE_PORT)
        self.commands: "queue.Queue[dict]" = queue.Queue()
        self.lock = threading.RLock()
        self.results: dict[str, dict] = {}
        self.events: dict[str, threading.Event] = {}
        self.hello: dict[str, Any] = {}
        self.last_seen: float = 0.0
        self.last_command_at: float = 0.0
        self.last_error: str = ""
        self.error: str = ""
        self.httpd: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None
        self.on_log: Callable[[str, str], None] | None = None
        self.logs: dict[str, list[str]] = {}

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> bool:
        if self.httpd is not None:
            return True
        try:
            handler = make_bridge_handler(self)
            self.httpd = ThreadingHTTPServer((self.host, self.port), handler)
            self.httpd.daemon_threads = True
            self.port = self.httpd.server_address[1]
            self.thread = threading.Thread(target=self.httpd.serve_forever, name="bridge", daemon=True)
            self.thread.start()
            self.error = ""
            LOG.info("bridge listening on %s", self.url)
            return True
        except OSError as exc:
            self.error = f"포트 {self.port} 를 열지 못했습니다: {exc}"
            LOG.warning("bridge start failed: %s", self.error)
            self.httpd = None
            return False

    def stop(self) -> None:
        if self.httpd is not None:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:  # noqa: BLE001
                pass
        self.httpd = None
        self.thread = None

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    # ------------------------------------------------------------------ state
    def connected(self) -> bool:
        return bool(self.last_seen and (time.time() - self.last_seen) < 45)

    def status(self) -> dict:
        with self.lock:
            pending = self.commands.qsize()
        return {
            "ok": True,
            "enabled": self.httpd is not None,
            "address": self.url,
            "port": self.port,
            "error": self.error,
            "extensionConnected": self.connected(),
            "extension": dict(self.hello) if self.connected() else {},
            "lastSeenSec": round(time.time() - self.last_seen, 1) if self.last_seen else None,
            "pending": pending,
            "lastCommandAt": iso(datetime.fromtimestamp(self.last_command_at)) if self.last_command_at else "",
            "lastError": self.last_error,
        }

    def touch(self) -> None:
        self.last_seen = time.time()

    # ------------------------------------------------------------------ commands
    def send(
        self,
        action: str,
        params: dict | None = None,
        timeout: float = 180.0,
        stop_event: threading.Event | None = None,
        on_log: Callable[[str], None] | None = None,
    ) -> dict:
        if self.httpd is None:
            return {
                "ok": False,
                "status": "error",
                "message": "PC 연결(브리지)이 꺼져 있습니다. 설정에서 포트를 확인해 주세요." + (f" ({self.error})" if self.error else ""),
                "downloads": [],
            }
        if not self.connected():
            return {
                "ok": False,
                "status": "error",
                "message": "WonyAutoExtension(브라우저 확장)이 연결되어 있지 않습니다. 크롬/엣지에서 확장이 켜져 있고, "
                "확장 설정의 PC 프로그램 연결 포트가 " + str(self.port) + " 인지 확인해 주세요.",
                "downloads": [],
            }
        job_id = "b" + secrets.token_hex(4)
        event = threading.Event()
        with self.lock:
            self.events[job_id] = event
            self.results[job_id] = {}
            self.logs[job_id] = []
        self.last_command_at = time.time()
        self.commands.put({"id": job_id, "action": action, "params": params or {}})
        deadline = time.time() + max(5.0, float(timeout))
        try:
            while time.time() < deadline:
                if stop_event is not None and stop_event.is_set():
                    return {"ok": False, "status": "stopped", "message": "사용자가 실행을 중지했습니다.", "downloads": []}
                if event.wait(0.4):
                    break
            with self.lock:
                payload = dict(self.results.get(job_id) or {})
                lines = list(self.logs.get(job_id) or [])
            if not payload:
                self.last_error = f"{action} 응답 시간 초과({int(timeout)}초)"
                return {
                    "ok": False,
                    "status": "error",
                    "message": f"브라우저 확장이 {int(timeout)}초 안에 결과를 보내지 않았습니다. 브라우저 화면을 확인해 주세요.",
                    "detail": "\n".join(lines[-20:]),
                    "downloads": [],
                }
            payload.setdefault("downloads", [])
            payload["logs"] = lines[-40:]
            return payload
        finally:
            with self.lock:
                self.results.pop(job_id, None)
                self.events.pop(job_id, None)

    # ------------------------------------------------------------------ hooks
    def receive_result(self, payload: dict) -> None:
        job_id = str(payload.get("id") or "")
        if not job_id:
            return
        with self.lock:
            self.results[job_id] = payload
            event = self.events.get(job_id)
        if event is not None:
            event.set()
        status = payload.get("status")
        if status in ("error", "timeout"):
            self.last_error = str(payload.get("message") or "")[:300]

    def receive_log(self, job_id: str, lines: list[str]) -> None:
        with self.lock:
            bucket = self.logs.setdefault(job_id, [])
            bucket.extend(str(line) for line in lines)
            del bucket[:-200]
        if self.on_log and job_id:
            for line in lines:
                try:
                    self.on_log(job_id, str(line))
                except Exception:  # noqa: BLE001
                    pass


def make_bridge_handler(server: BridgeServer):
    class Handler(BaseHTTPRequestHandler):
        server_version = "WonyAutoRunnerBridge/2.0"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # noqa: A003
            LOG.debug("bridge %s %s", self.address_string(), fmt % args)

        # ---------------------------------------------------------- helpers
        def _origin(self) -> str:
            return self.headers.get("Origin") or ""

        def _origin_ok(self) -> bool:
            origin = self._origin()
            if not origin:
                return True  # curl·로컬 도구
            return origin.startswith("chrome-extension://") or origin.startswith("moz-extension://")

        def _cors(self) -> None:
            origin = self._origin()
            if origin.startswith(("chrome-extension://", "moz-extension://")):
                self.send_header("Access-Control-Allow-Origin", origin)
            elif not origin:
                self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Max-Age", "600")

        def _send(self, payload: dict, status: int = 200) -> None:
            data = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self._cors()
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _body(self) -> dict:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length <= 0 or length > MAX_BODY:
                return {}
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8") or "{}")
            except ValueError:
                return {}
            return data if isinstance(data, dict) else {}

        # ---------------------------------------------------------- verbs
        def do_OPTIONS(self):  # noqa: N802
            self.send_response(204)
            self._cors()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):  # noqa: N802
            if not self._origin_ok():
                self._send({"ok": False, "message": "허용되지 않은 요청입니다."}, 403)
                return
            path = urlparse(self.path).path.rstrip("/") or "/"
            if path == "/api/bridge/ping":
                self._send(server.status())
                return
            if path == "/api/bridge/next":
                query = urlparse(self.path).query
                wait = 25.0
                for chunk in query.split("&"):
                    if chunk.startswith("wait="):
                        try:
                            wait = float(chunk.split("=", 1)[1])
                        except ValueError:
                            wait = 25.0
                wait = max(1.0, min(30.0, wait))
                server.touch()
                try:
                    command = server.commands.get(timeout=wait)
                except queue.Empty:
                    self._send({"ok": True, "command": None, "pollMs": 1000})
                    return
                self._send({"ok": True, "command": command})
                return
            if path == "/api/bridge/status":
                self._send(server.status())
                return
            self._send({"ok": False, "message": "없는 요청입니다."}, 404)

        def do_POST(self):  # noqa: N802
            if not self._origin_ok():
                self._send({"ok": False, "message": "허용되지 않은 요청입니다."}, 403)
                return
            path = urlparse(self.path).path.rstrip("/") or "/"
            body = self._body()
            if path == "/api/bridge/hello":
                server.hello = {
                    "id": str(body.get("id") or ""),
                    "version": str(body.get("version") or ""),
                    "client": str(body.get("client") or ""),
                    "platform": str(body.get("platform") or ""),
                    "at": iso(),
                }
                server.touch()
                LOG.info("bridge hello: %s v%s", server.hello.get("id"), server.hello.get("version"))
                self._send({"ok": True, "pollMs": 1000, "server": "WonyAutoRunner"})
                return
            if path == "/api/bridge/result":
                server.receive_result(body)
                server.touch()
                self._send({"ok": True})
                return
            if path == "/api/bridge/log":
                server.receive_log(str(body.get("id") or ""), list(body.get("lines") or []))
                server.touch()
                self._send({"ok": True})
                return
            self._send({"ok": False, "message": "없는 요청입니다."}, 404)

    return Handler
