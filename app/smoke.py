"""빌드된 exe 자체 점검 모드.

`WonyAutoRunner.exe --smoke-test --smoke-out smoke.json` 으로 실행하면
대시보드·작업 저장·실행·일시정지·비밀번호 보관함·예시 목록을 실제로 한 번씩
확인하고 결과를 JSON 으로 남긴다. 브라우저·트레이를 띄우지 않는다.
"""

from __future__ import annotations

import json
import shutil
import socket
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .engine import Engine
from .secrets import SecretStore
from .server import AppServer
from .store import Store
from .util import LOG, iso
from .version import VERSION


def _free_port(preferred: int) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", preferred))
            return preferred
        except OSError:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])


def _http(url: str, token: str = "", timeout: float = 5.0) -> tuple[int, dict]:
    headers = {"X-Wony-Token": token} if token else {}
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
            return response.status, json.loads(raw or "{}")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        return exc.code, json.loads(raw or "{}")


def run_smoke(port: int = 8799, out_path: str | None = None, timeout: int = 120) -> int:
    started = time.time()
    steps: list[dict[str, Any]] = []
    base = Path(tempfile.mkdtemp(prefix="wony-smoke-"))
    store = Store(base=base)
    secrets = SecretStore(base=base)
    engine = Engine(store, secrets=secrets)
    server: AppServer | None = None
    ok = True

    def record(name: str, passed: bool, detail: str = "") -> None:
        steps.append({"name": name, "ok": bool(passed), "detail": detail})

    try:
        server = AppServer(store, engine, port=_free_port(port))
        server.start()
        engine.start()
        record("dashboard starts", server.port > 0, server.url)

        status, payload = _http(f"http://127.0.0.1:{server.port}/api/health")
        passed = status == 200 and payload.get("app") == "WonyAutoRunner" and payload.get("version") == VERSION
        record("health", passed, f"status={status} version={payload.get('version')}")

        status, state = _http(f"http://127.0.0.1:{server.port}/api/state", server.token)
        record("state", status == 200 and state.get("ok") is True, f"tasks={len(state.get('tasks') or [])}")

        status, templates = _http(f"http://127.0.0.1:{server.port}/api/templates", server.token)
        record("templates", status == 200 and len(templates.get("templates") or []) >= 2)

        # 1) 아주 짧은 대기 작업을 만들어 실제로 실행한다.
        status, body = _http_json(
            f"http://127.0.0.1:{server.port}/api/tasks",
            server.token,
            {"name": "스모크 대기", "steps": [{"type": "wait", "ms": 250}]},
        )
        task_id = (body.get("task") or {}).get("id")
        record("create task", status == 200 and bool(task_id))
        status, _ = _http_json(
            f"http://127.0.0.1:{server.port}/api/tasks/{task_id}/run", server.token, {}
        )
        record("submit run", status == 200)
        finished = _wait_for(lambda: _task_status(server, task_id), timeout=20)
        record("wait run success", finished == "success", f"status={finished}")

        # 2) 일시정지 → 계속하기.
        status, body = _http_json(
            f"http://127.0.0.1:{server.port}/api/tasks",
            server.token,
            {
                "name": "스모크 일시정지",
                "steps": [{"type": "pause", "message": "계속하기 테스트", "timeoutSec": 30}],
            },
        )
        pause_id = (body.get("task") or {}).get("id")
        _http_json(f"http://127.0.0.1:{server.port}/api/tasks/{pause_id}/run", server.token, {})
        paused = _wait_for(lambda: _pause_active(server), timeout=10)
        record("pause reached", bool(paused))
        status, _ = _http_json(f"http://127.0.0.1:{server.port}/api/pause/continue", server.token, {})
        record("continue", status == 200)
        finished = _wait_for(lambda: _task_status(server, pause_id), timeout=20)
        record("pause run success", finished == "success", f"status={finished}")

        # 2-1) 녹화 API — 가짜 훅으로 시작·기록·중지 흐름을 확인한다.
        #      (주소를 비워 두어 실제 브라우저가 뜨지 않게 한다)
        class _FakeRecordHook:
            def __init__(self, compiler, on_finish=None):
                self.compiler = compiler
                self.on_finish = on_finish

            def start(self):
                return True

            def stop(self):
                return None

        server.recorder.hook_factory = _FakeRecordHook
        status, rec = _http_json(
            f"http://127.0.0.1:{server.port}/api/record/start",
            server.token,
            {"recordWaits": False},
        )
        started = status == 200 and rec.get("ok") is True
        hook = server.recorder.hook
        if hook is not None:
            hook.compiler.click(30, 40, "left", "Chrome")
            hook.compiler.char("smoke")
        status, stopped = _http_json(
            f"http://127.0.0.1:{server.port}/api/record/stop", server.token, {}
        )
        record(
            "record api",
            started
            and stopped.get("ok") is True
            and [step.get("type") for step in stopped.get("steps") or []] == ["screen_click", "type_text"],
            f"steps={len(stopped.get('steps') or [])}",
        )
        status, rec_status = _http(f"http://127.0.0.1:{server.port}/api/record/status", server.token)
        record("record status", status == 200 and rec_status.get("active") is False and rec_status.get("finished") is True)

        # 3) 비밀번호 보관함 — 값은 조회에 나오지 않아야 한다.
        status, body = _http_json(
            f"http://127.0.0.1:{server.port}/api/secrets",
            server.token,
            {"name": "smoke_pw", "value": "test-value-1234"},
        )
        record("secret save", status == 200 and body.get("ok") is True)
        status, listing = _http(f"http://127.0.0.1:{server.port}/api/secrets", server.token)
        raw = json.dumps(listing, ensure_ascii=False)
        record(
            "secret hidden",
            status == 200 and "test-value-1234" not in raw and any(i.get("name") == "smoke_pw" for i in listing.get("items") or []),
        )
        record("secret read", secrets.read("smoke_pw") == "test-value-1234")

        # 4) PC 기능 조회(Windows 면 실제 값, 아니면 친절한 실패).
        status, pointer = _http(f"http://127.0.0.1:{server.port}/api/pointer", server.token)
        record("pointer endpoint", status == 200 and "ok" in pointer, str(pointer.get("message") or pointer.get("x")))
        status, windows = _http(f"http://127.0.0.1:{server.port}/api/windows", server.token)
        record("windows endpoint", status == 200 and isinstance(windows.get("windows"), list))
        status, profiles = _http(f"http://127.0.0.1:{server.port}/api/chrome-profiles", server.token)
        record(
            "chrome profiles endpoint",
            status == 200 and isinstance(profiles.get("profiles"), list) and "message" in profiles,
            str(profiles.get("message") or len(profiles.get("profiles") or [])),
        )

        # 5) 내보내기·가져오기.
        status, exported = _http(f"http://127.0.0.1:{server.port}/api/state", server.token)
        record("state after runs", status == 200 and len(exported.get("tasks") or []) >= 2)
    except Exception as exc:  # noqa: BLE001
        ok = False
        record("exception", False, str(exc))
        LOG.exception("smoke failed")
    finally:
        try:
            if server is not None:
                server.stop()
            engine.shutdown()
        except Exception:  # noqa: BLE001
            pass
        shutil.rmtree(base, ignore_errors=True)

    ok = ok and all(step["ok"] for step in steps)
    result = {
        "ok": ok,
        "version": VERSION,
        "startedAt": iso(),
        "durationSec": round(time.time() - started, 2),
        "steps": steps,
    }
    if out_path:
        try:
            Path(out_path).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
    LOG.info("smoke result: %s", json.dumps(result, ensure_ascii=False))
    return 0 if ok else 1


def _http_json(url: str, token: str, payload: dict) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, headers={"X-Wony-Token": token, "Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8") or "{}")


def _state(server: AppServer) -> dict:
    status, payload = _http(f"http://127.0.0.1:{server.port}/api/state", server.token)
    return payload if status == 200 else {}


def _task_status(server: AppServer, task_id: str) -> str:
    for task in _state(server).get("tasks") or []:
        if task.get("id") == task_id:
            last = task.get("lastRun") or {}
            return last.get("status") or ""
    return ""


def _pause_active(server: AppServer) -> bool:
    return bool((_state(server).get("engine") or {}).get("pause", {}).get("active"))


def _wait_for(predicate, timeout: float):
    end = time.time() + timeout
    value = None
    while time.time() < end:
        value = predicate()
        if value:
            return value
        time.sleep(0.25)
    return value
