"""빌드 검증용 스모크 테스트.

`WonyAutoRunner.exe --smoke-test` 로 실행하면
1) 로컬 HTTP 서버 기동  2) 대시보드 응답  3) API 응답
4) Playwright 드라이버 로드  5) Edge/Chrome 실제 실행 + 페이지 조작
을 확인하고 결과를 JSON으로 남긴 뒤 종료 코드로 알린다.
"""

from __future__ import annotations

import json
import os
import socket
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .paths import data_dir, profile_dir
from .store import Store
from .util import LOG, atomic_write_json, iso
from .version import VERSION


def _free_port(preferred: int) -> int:
    for port in range(preferred, preferred + 40):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return preferred


def _http_get(url: str, token: str = "", timeout: float = 5.0) -> tuple[int, bytes]:
    request = urllib.request.Request(url)
    if token:
        request.add_header("X-Wony-Token", token)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.status, response.read()


def run_smoke(port: int = 8799, out_path: str | None = None, timeout: int = 300) -> int:
    from .engine import Engine
    from .server import AppServer

    started = time.time()
    steps: list[dict] = []
    error = ""
    ok = False

    def step(name: str, func):
        nonlocal error
        began = time.time()
        try:
            detail = func()
            steps.append({"name": name, "ok": True, "detail": str(detail or ""), "ms": int((time.time() - began) * 1000)})
            return True
        except Exception as exc:  # noqa: BLE001
            error = f"{name}: {exc}"
            steps.append({"name": name, "ok": False, "detail": str(exc), "ms": int((time.time() - began) * 1000)})
            LOG.exception("smoke step failed: %s", name)
            return False

    tmp_root = Path(tempfile.mkdtemp(prefix="wony-smoke-"))
    store = Store(base=tmp_root / "data")
    try:
        store.update_settings({"bridgePort": _free_port(17891)})
    except Exception:  # noqa: BLE001
        pass
    engine = Engine(store)
    chosen_port = _free_port(port)
    server = AppServer(store, engine, port=chosen_port)
    state: dict = {}

    def boot():
        server.start()
        engine.start_bridge()
        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                status, body = _http_get(f"http://127.0.0.1:{server.port}/api/health")
                payload = json.loads(body.decode("utf-8"))
                if status == 200 and payload.get("ok") and payload.get("version") == VERSION:
                    state["token"] = server.token
                    return f"http://127.0.0.1:{server.port} (v{payload['version']})"
            except (urllib.error.URLError, ConnectionError, ValueError):
                time.sleep(0.3)
        raise RuntimeError("health 엔드포인트가 응답하지 않습니다.")

    def dashboard():
        status, body = _http_get(f"http://127.0.0.1:{server.port}/")
        text = body.decode("utf-8", errors="replace")
        if status != 200:
            raise RuntimeError(f"HTTP {status}")
        for token in ("WonyAutoRunner", "app.js", "__WONY__"):
            if token not in text:
                raise RuntimeError(f"대시보드에 {token} 가 없습니다")
        if "__WONY_TOKEN__" in text:
            raise RuntimeError("토큰이 주입되지 않았습니다")
        return f"{len(text)} bytes"

    def api_state():
        status, body = _http_get(f"http://127.0.0.1:{server.port}/api/state", token=state.get("token", ""))
        payload = json.loads(body.decode("utf-8"))
        if status != 200 or not payload.get("ok"):
            raise RuntimeError(f"state 응답 오류: {status}")
        return f"tasks={len(payload.get('tasks') or [])}"

    def store_roundtrip():
        task = store.add({"name": "스모크 테스트", "startUrl": "https://example.com", "mode": "script"})
        payload = store.export_payload()
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        added, _ = store.import_payload(json.loads(raw.decode("utf-8")))
        if not added:
            raise RuntimeError("가져오기가 동작하지 않습니다")
        store.delete(task["id"])
        return f"task id={task['id']}"

    def bridge_step():
        status = engine.bridge_status()
        if not status.get("enabled"):
            raise RuntimeError("브리지가 켜지지 않았습니다: " + str(status.get("error")))
        status_code, body = _http_get(f"http://127.0.0.1:{engine.bridge.port}/api/bridge/ping")
        payload = json.loads(body.decode("utf-8"))
        if status_code != 200 or not payload.get("ok"):
            raise RuntimeError("브리지 ping 응답 오류")
        return f"{payload.get('address')} · connected={payload.get('extensionConnected')}"

    def secrets_roundtrip():
        engine.secrets.set("smoke_pw", "1234")
        if engine.secrets.read("smoke_pw") != "1234":
            raise RuntimeError("비밀번호 읽기 실패")
        if not engine.secrets.has("smoke_pw"):
            raise RuntimeError("비밀번호 등록 확인 실패")
        engine.secrets.delete("smoke_pw")
        return "set/read/delete OK"

    def templates_step():
        from .templates import list_templates, get_template

        items = list_templates()
        if not items:
            raise RuntimeError("템플릿이 없습니다")
        kb = get_template("kb-bank-excel")
        if not kb or not kb["task"].get("steps"):
            raise RuntimeError("KB 템플릿이 비어 있습니다")
        created = store.add(dict(kb["task"]))
        store.delete(created["id"])
        return f"{len(items)}개 · KB 단계 {len(kb['task']['steps'])}개"

    def desktop_engine():
        task = {"name": "smoke", "mode": "steps", "timeoutSeconds": 30, "steps": [{"type": "wait", "ms": 150}]}
        if engine._needs_playwright(task):
            raise RuntimeError("PC 단계인데 Playwright 가 필요하다고 판단했습니다")
        result = engine._run_desktop_steps(task)
        if result.get("status") != "success":
            raise RuntimeError(f"PC 단계 실행 실패: {result}")
        sample = {"type": "type_text", "secretRef": "smoke_pw", "text": "secret"}
        engine.secrets.set("smoke_pw", "abcd")
        try:
            value = engine._resolve_secret(sample)
        finally:
            engine.secrets.delete("smoke_pw")
        if value != "abcd":
            raise RuntimeError("비밀번호 참조 해석 실패")
        return "wait 단계 · secretRef 해석 OK"

    def playwright_driver():
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            try:
                version = pw.chromium.executable_path
            except Exception:  # noqa: BLE001
                version = ""
            state["pw"] = True
            return f"driver={pw.chromium.name} path={version[:60] or 'channel'}"

    def browser_launch():
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            context = engine._launch(pw, {"name": "_smoke"}, headless=True)
            try:
                page = context.pages[0] if context.pages else context.new_page()
                page.set_content(
                    "<html><body><h1 id='t'>스모크</h1>"
                    "<script>window._AUTO_RUNNER_DONE='ok'</script></body></html>"
                )
                text = page.inner_text("#t")
                flag = page.evaluate("() => window._AUTO_RUNNER_DONE")
                if text != "스모크" or flag != "ok":
                    raise RuntimeError("페이지 조작 결과가 올바르지 않습니다")
                shot = tmp_root / "smoke.png"
                page.screenshot(path=str(shot))
                if not shot.exists() or shot.stat().st_size < 1000:
                    raise RuntimeError("스크린샷 저장 실패")
            finally:
                context.close()
        return f"channel={engine.browser_info.get('channel')}"

    ok = True
    ok = step("데이터 폴더/저장소", lambda: str(store.base)) and ok
    ok = step("저장·내보내기·가져오기", store_roundtrip) and ok
    ok = step("비밀번호 보관함", secrets_roundtrip) and ok
    ok = step("원클릭 템플릿", templates_step) and ok
    ok = step("PC 단계 엔진", desktop_engine) and ok
    ok = step("HTTP 서버 기동", boot) and ok
    if ok:
        ok = step("대시보드 화면", dashboard) and ok
        ok = step("API /api/state", api_state) and ok
        ok = step("확장 브리지", bridge_step) and ok
    ok = step("Playwright 드라이버", playwright_driver) and ok
    ok = step("Edge/Chrome 실행", browser_launch) and ok

    try:
        server.stop()
    except Exception:  # noqa: BLE001
        pass

    result = {
        "ok": bool(ok),
        "version": VERSION,
        "profileDir": str(profile_dir()),
        "dataDir": str(data_dir()),
        "durationSec": round(time.time() - started, 1),
        "finishedAt": iso(),
        "steps": steps,
        "error": error,
        "python": os.sys.version.split()[0],
    }

    targets = []
    if out_path:
        targets.append(Path(out_path))
    targets.append(data_dir() / "logs" / "smoke.json")
    for target in targets:
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(target, result)
        except OSError:
            pass

    try:
        with (data_dir() / "logs" / "smoke.txt").open("w", encoding="utf-8") as fp:
            for row in steps:
                fp.write(f"[{'OK ' if row['ok'] else 'FAIL'}] {row['name']} ({row['ms']}ms) {row['detail']}\n")
            fp.write(f"result: {'PASS' if ok else 'FAIL'} {error}\n")
    except OSError:
        pass

    LOG.info("smoke test %s: %s", "PASS" if ok else "FAIL", error)
    return 0 if ok else 1
