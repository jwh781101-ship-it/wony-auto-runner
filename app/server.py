"""로컬 웹 대시보드 HTTP 서버 (127.0.0.1 전용)."""

from __future__ import annotations

import json
import os
import socket
import secrets
import subprocess
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import schedule as sched
from .engine import Engine
from . import osauto
from .paths import IS_WINDOWS, data_dir, logs_dir, profile_dir, resource
from .store import Store, parse_import_bytes
from .templates import get_template, list_templates
from .util import LOG, iso, now
from .version import VERSION, APP_NAME

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/recorder.js": ("recorder.js", "application/javascript; charset=utf-8"),
}

MAX_BODY = 8 * 1024 * 1024


def friendly_dt(dt: datetime | None) -> str:
    if dt is None:
        return "-"
    today = datetime.now().date()
    delta = (dt.date() - today).days
    if delta == 0:
        return f"오늘 {dt:%H:%M}"
    if delta == 1:
        return f"내일 {dt:%H:%M}"
    if delta == -1:
        return f"어제 {dt:%H:%M}"
    weekday = "월화수목금토일"[dt.weekday()]
    return f"{dt:%m-%d}({weekday}) {dt:%H:%M}"


def normalize_url(value: str) -> str:
    url = (value or "").strip()
    if not url:
        return ""
    if url.lower().startswith(("http://", "https://", "file://")):
        return url
    return "https://" + url


def open_path(path: str | Path) -> bool:
    target = str(path)
    try:
        if IS_WINDOWS:
            os.startfile(target)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", target])
        else:
            subprocess.Popen(["xdg-open", target])
        return True
    except Exception:  # noqa: BLE001
        LOG.warning("open folder failed: %s", target)
        return False


class AppServer:
    def __init__(self, store: Store, engine: Engine, port: int = 8765, on_quit=None) -> None:
        self.store = store
        self.engine = engine
        self.port = port
        self.on_quit = on_quit
        self.token = secrets.token_urlsafe(18)
        self.httpd: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None
        self.started_at = iso()

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        handler = make_handler(self)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="http", daemon=True)
        self.thread.start()
        LOG.info("dashboard: http://127.0.0.1:%s", self.port)

    def stop(self) -> None:
        if self.httpd:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:  # noqa: BLE001
                pass

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    # ------------------------------------------------------------------ payloads
    def state_payload(self) -> dict:
        tasks = []
        moment = now()
        for task in self.store.tasks():
            upcoming = sched.next_run(task.get("schedule"), moment)
            running = bool(self.engine.current and self.engine.current.get("taskId") == task["id"])
            tasks.append(
                {
                    **task,
                    "nextRun": iso(upcoming) if upcoming else None,
                    "nextRunText": friendly_dt(upcoming),
                    "scheduleText": sched.describe(task.get("schedule")),
                    "running": running,
                    "downloadPath": str(self.engine.download_dir_for(task, create=False)),
                }
            )
        record = dict(self.engine.record_state)
        if record.get("status") != "done":
            record.pop("steps", None)
        return {
            "ok": True,
            "app": APP_NAME,
            "version": VERSION,
            "port": self.port,
            "hostname": socket.gethostname(),
            "platform": sys.platform,
            "dataDir": str(data_dir()),
            "profileDir": str(profile_dir()),
            "startedAt": self.started_at,
            "serverTime": iso(),
            "settings": self.store.settings,
            "browser": self.engine.browser_info,
            "bridge": self.engine.bridge_status(),
            "secrets": self.engine.secrets.list(),
            "templates": list_templates(),
            "platform": sys.platform,
            "engine": {
                "busy": self.engine.busy_reason(),
                "current": self.engine.current,
                "currentLogs": self.engine.current_logs[-25:],
                "login": self.engine.login_state,
                "record": record,
            },
            "tasks": tasks,
            "runs": self.store.recent_runs(40),
        }

    # ------------------------------------------------------------------ routes
    def handle_api(self, handler, method: str, path: str, query: dict, body: bytes) -> bool:
        """True를 돌려주면 이미 응답을 보냈다는 뜻."""
        clean = path.rstrip("/") or "/"
        parts = [unquote(p) for p in clean.split("/") if p]

        if clean == "/api/health":
            handler.send_json(
                {
                    "ok": True,
                    "app": APP_NAME,
                    "version": VERSION,
                    "port": self.port,
                    "time": iso(),
                }
            )
            return True

        if method == "GET" and clean == "/api/state":
            handler.send_json(self.state_payload())
            return True

        if method == "GET" and clean == "/api/export":
            payload = self.store.export_payload()
            data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
            filename = f"wony-tasks-{datetime.now():%Y%m%d-%H%M}.json"
            handler.send_bytes(
                data,
                "application/json; charset=utf-8",
                extra={"Content-Disposition": f'attachment; filename="{filename}"'},
            )
            return True

        if method == "POST" and clean == "/api/import":
            self._import(handler, body)
            return True

        if method == "POST" and clean == "/api/settings":
            patch = self._json_body(body)
            if "autostart" in patch:
                from .autostart import set_enabled

                ok, message = set_enabled(bool(patch["autostart"]))
                patch["autostart"] = bool(patch["autostart"]) and ok
                if not ok:
                    handler.send_json({"ok": False, "message": message, "settings": self.store.settings}, 400)
                    return True
            before = self.store.settings
            settings = self.store.update_settings(patch)
            bridge_changed = (
                bool(before.get("bridgeEnabled")) != bool(settings.get("bridgeEnabled"))
                or int(before.get("bridgePort") or 0) != int(settings.get("bridgePort") or 0)
            )
            if bridge_changed:
                self.engine.restart_bridge()
            bridge = self.engine.bridge_status()
            handler.send_json({"ok": True, "settings": settings, "bridge": bridge})
            return True

        if method == "GET" and clean == "/api/templates":
            handler.send_json({"ok": True, "templates": list_templates()})
            return True

        if method == "POST" and len(parts) == 3 and parts[0] == "api" and parts[1] == "templates":
            template = get_template(parts[2])
            if not template:
                handler.send_json({"ok": False, "message": "템플릿을 찾을 수 없습니다."}, 404)
                return True
            created = self.store.add(dict(template["task"]))
            handler.send_json({"ok": True, "task": created, "template": template["id"]})
            return True

        if method == "GET" and clean == "/api/bridge/status":
            handler.send_json({"ok": True, "bridge": self.engine.bridge_status()})
            return True

        if method == "POST" and clean == "/api/bridge/test":
            status = self.engine.bridge_status()
            if not status.get("extensionConnected"):
                handler.send_json(
                    {
                        "ok": False,
                        "bridge": status,
                        "message": "브라우저 확장이 연결되어 있지 않습니다. 크롬/엣지에서 WonyAutoExtension 을 켜고 옵션의 PC 프로그램 연결 포트를 확인해 주세요.",
                    },
                    409,
                )
                return True
            result = self.engine.bridge.send("ping", {}, timeout=8)
            ok = result.get("status") == "success"
            handler.send_json(
                {
                    "ok": ok,
                    "bridge": self.engine.bridge_status(),
                    "result": result,
                    "message": result.get("message") if ok else (result.get("message") or "확장 응답이 없습니다"),
                },
                200 if ok else 409,
            )
            return True

        if method == "GET" and clean == "/api/pointer":
            handler.send_json(osauto.pointer_position())
            return True

        if method == "GET" and clean == "/api/secrets":
            handler.send_json({"ok": True, "items": self.engine.secrets.list(), "platform": sys.platform})
            return True

        if method == "POST" and clean == "/api/secrets":
            data = self._json_body(body)
            try:
                info = self.engine.secrets.set(str(data.get("name") or ""), str(data.get("value") or ""))
            except ValueError as exc:
                handler.send_json({"ok": False, "message": str(exc)}, 400)
                return True
            handler.send_json({"ok": True, "item": info, "items": self.engine.secrets.list()})
            return True

        if method == "DELETE" and len(parts) == 3 and parts[0] == "api" and parts[1] == "secrets":
            removed = self.engine.secrets.delete(parts[2])
            handler.send_json({"ok": removed, "items": self.engine.secrets.list()})
            return True

        if method == "POST" and clean == "/api/tasks":
            data = self._json_body(body)
            data["startUrl"] = normalize_url(data.get("startUrl") or "")
            task = self.store.add(data)
            handler.send_json({"ok": True, "task": task})
            return True

        if method == "POST" and clean == "/api/record/start":
            data = self._json_body(body)
            ok, message = self.engine.start_recording(normalize_url(data.get("url") or ""), data.get("name") or "")
            handler.send_json({"ok": ok, "message": message, "record": self.engine.record_state}, 200 if ok else 409)
            return True

        if method == "GET" and clean == "/api/record/status":
            handler.send_json({"ok": True, "record": self.engine.record_state})
            return True

        if method == "POST" and clean == "/api/record/cancel":
            self.engine.cancel_recording()
            handler.send_json({"ok": True})
            return True

        if method == "POST" and clean == "/api/login/open":
            data = self._json_body(body)
            ok, message = self.engine.open_login(normalize_url(data.get("url") or ""))
            handler.send_json({"ok": ok, "message": message, "login": self.engine.login_state}, 200 if ok else 409)
            return True

        if method == "POST" and clean == "/api/login/close":
            self.engine.close_login()
            handler.send_json({"ok": True})
            return True

        if method == "POST" and clean == "/api/login/continue":
            self.engine.login_wait_skip.set()
            handler.send_json({"ok": True, "message": "로그인 대기를 건너뛰고 다음 단계로 진행합니다."})
            return True

        if method == "POST" and clean == "/api/stop":
            stopped = self.engine.stop_current()
            handler.send_json({"ok": stopped, "message": "중지 요청을 보냈습니다." if stopped else "실행 중인 작업이 없습니다."})
            return True

        if method == "POST" and clean == "/api/open-folder":
            data = self._json_body(body)
            target = ""
            if data.get("taskId"):
                task = self.store.get(str(data["taskId"]))
                if task:
                    target = str(self.engine.download_dir_for(task))
            elif data.get("which") == "data":
                target = str(data_dir())
            elif data.get("which") == "logs":
                target = str(logs_dir())
            elif data.get("which") == "profile":
                target = str(profile_dir())
            elif data.get("which") == "downloads":
                from .paths import default_download_root

                target = str(default_download_root())
            ok = open_path(target) if target else False
            handler.send_json({"ok": ok, "path": target, "message": "" if ok else "폴더를 열지 못했습니다."})
            return True

        if method == "POST" and clean == "/api/quit":
            handler.send_json({"ok": True, "message": "프로그램을 종료합니다."})
            threading.Thread(target=self._deferred_quit, daemon=True).start()
            return True

        if len(parts) >= 3 and parts[0] == "api" and parts[1] == "tasks":
            task_id = parts[2]
            rest = parts[3:]
            return self._task_route(handler, method, task_id, rest, body)

        handler.send_json({"ok": False, "message": "알 수 없는 요청입니다."}, 404)
        return True

    def _deferred_quit(self) -> None:
        time.sleep(0.4)
        if self.on_quit:
            self.on_quit()

    def _task_route(self, handler, method: str, task_id: str, rest: list[str], body: bytes) -> bool:
        task = self.store.get(task_id)
        if not task:
            handler.send_json({"ok": False, "message": "작업을 찾을 수 없습니다."}, 404)
            return True

        if method in ("PUT", "PATCH") and not rest:
            data = self._json_body(body)
            if "startUrl" in data:
                data["startUrl"] = normalize_url(data.get("startUrl") or "")
            updated = self.store.update(task_id, data)
            handler.send_json({"ok": bool(updated), "task": updated})
            return True

        if method == "DELETE" and not rest:
            ok = self.store.delete(task_id)
            handler.send_json({"ok": ok})
            return True

        if method == "POST" and rest == ["run"]:
            ok, message = self.engine.submit_run(task_id, trigger="manual")
            handler.send_json({"ok": ok, "message": message}, 200 if ok else 409)
            return True

        if method == "POST" and rest == ["toggle"]:
            updated = self.store.patch(task_id, {"enabled": not task.get("enabled", True)})
            handler.send_json({"ok": True, "task": updated})
            return True

        if method == "POST" and rest == ["duplicate"]:
            clone = dict(task)
            clone.pop("id", None)
            clone["name"] = f"{task.get('name')} (복사)"
            clone["lastRun"] = None
            clone["lastSlot"] = ""
            clone["enabled"] = False
            created = self.store.add(clone)
            handler.send_json({"ok": True, "task": created})
            return True

        if method == "GET" and rest == ["runs"]:
            rows = [r for r in self.store.recent_runs(300) if r.get("taskId") == task_id][:60]
            handler.send_json({"ok": True, "runs": rows})
            return True

        handler.send_json({"ok": False, "message": "알 수 없는 작업 요청입니다."}, 404)
        return True

    def _import(self, handler, body: bytes) -> None:
        try:
            payload = parse_import_bytes(body)
        except ValueError as exc:
            handler.send_json({"ok": False, "message": f"JSON을 읽지 못했습니다: {exc}"}, 400)
            return
        except json.JSONDecodeError as exc:
            handler.send_json({"ok": False, "message": f"JSON 형식이 올바르지 않습니다: {exc}"}, 400)
            return
        try:
            added, skipped = self.store.import_payload(payload)
        except ValueError as exc:
            handler.send_json({"ok": False, "message": str(exc)}, 400)
            return
        message = f"{len(added)}개 작업을 가져왔습니다."
        if skipped:
            message += f" (건너뜀 {len(skipped)}건)"
        handler.send_json({"ok": True, "added": added, "skipped": skipped, "message": message})

    @staticmethod
    def _json_body(body: bytes) -> dict:
        if not body:
            return {}
        data = json.loads(body.decode("utf-8", errors="replace") or "{}")
        if not isinstance(data, dict):
            raise ValueError("JSON 객체가 필요합니다.")
        return data


def make_handler(server: AppServer):
    class Handler(BaseHTTPRequestHandler):
        server_version = f"{APP_NAME}/{VERSION}"
        protocol_version = "HTTP/1.1"

        # ---------------------------------------------------------- helpers
        def log_message(self, fmt, *args):  # noqa: A003 - http.server signature
            LOG.debug("http %s - %s", self.address_string(), fmt % args)

        def _cors_safe_ok(self) -> bool:
            host = (self.headers.get("Host") or "").lower()
            allowed = {f"127.0.0.1:{server.port}", f"localhost:{server.port}", f"[::1]:{server.port}"}
            return host in allowed

        def _token_ok(self) -> bool:
            supplied = self.headers.get("X-Wony-Token") or ""
            return secrets.compare_digest(supplied, server.token)

        def send_json(self, payload: dict, status: int = 200) -> None:
            data = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
            self.send_bytes(data, "application/json; charset=utf-8", status=status)

        def send_bytes(self, data: bytes, content_type: str, status: int = 200, extra: dict | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            for key, value in (extra or {}).items():
                self.send_header(key, value)
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def read_body(self) -> bytes:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length <= 0:
                return b""
            if length > MAX_BODY:
                return b""
            return self.rfile.read(length)

        def _dispatch(self, method: str) -> None:
            if not self._cors_safe_ok():
                self.send_json({"ok": False, "message": "허용되지 않은 접근입니다."}, 403)
                return
            parsed = urlsplit(self.path)
            path = parsed.path
            query = {}
            if parsed.query:
                for chunk in parsed.query.split("&"):
                    if "=" in chunk:
                        key, value = chunk.split("=", 1)
                        query[key] = value
            body = self.read_body() if method in ("POST", "PUT", "PATCH") else b""

            if path.startswith("/api/"):
                if path.rstrip("/") != "/api/health" and not self._token_ok():
                    self.send_json({"ok": False, "message": "토큰이 필요합니다. 대시보드를 새로 열어 주세요."}, 401)
                    return
                try:
                    server.handle_api(self, method, path, query, body)
                except json.JSONDecodeError as exc:
                    self.send_json({"ok": False, "message": f"잘못된 JSON: {exc}"}, 400)
                except Exception as exc:  # noqa: BLE001
                    LOG.exception("api error %s %s", method, path)
                    self.send_json({"ok": False, "message": f"서버 오류: {exc}"}, 500)
                return

            if method != "GET":
                self.send_json({"ok": False, "message": "GET 요청만 지원합니다."}, 405)
                return

            entry = STATIC_FILES.get(path)
            if entry is None:
                self.send_json({"ok": False, "message": "없는 페이지입니다."}, 404)
                return
            filename, ctype = entry
            file_path = resource("app", "web", filename)
            try:
                data = file_path.read_bytes()
            except OSError:
                self.send_json({"ok": False, "message": "화면 파일을 찾지 못했습니다."}, 500)
                return
            if filename == "index.html":
                text = data.decode("utf-8")
                text = text.replace("__WONY_TOKEN__", server.token)
                text = text.replace("__WONY_VERSION__", VERSION)
                text = text.replace("__WONY_PORT__", str(server.port))
                data = text.encode("utf-8")
            self.send_bytes(data, ctype)

        def do_GET(self):  # noqa: N802
            self._dispatch("GET")

        def do_POST(self):  # noqa: N802
            self._dispatch("POST")

        def do_PUT(self):  # noqa: N802
            self._dispatch("PUT")

        def do_PATCH(self):  # noqa: N802
            self._dispatch("PATCH")

        def do_DELETE(self):  # noqa: N802
            self._dispatch("DELETE")

    return Handler
