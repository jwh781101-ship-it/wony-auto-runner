"""v2 기능 테스트: PC 단계 · 브리지 · 비밀번호 · 템플릿 · 새 API."""

import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest


def http(url, method="GET", body=None, headers=None, origin=None, timeout=10):
    data = None
    hdrs = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    if origin:
        hdrs["Origin"] = origin
    request = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
            return response.status, json.loads(raw or "{}")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        return exc.code, json.loads(raw or "{}")


def call(server, path, method="GET", body=None, token=True, raw=None):
    headers = {}
    data = None
    if raw is not None:
        data = raw.encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["X-Wony-Token"] = server.token
    request = urllib.request.Request(f"http://127.0.0.1:{server.port}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


# ---------------------------------------------------------------- 단계 정규화

def test_normalize_v2_steps():
    from app.store import normalize_steps

    steps = normalize_steps(
        [
            {"type": "launch_app", "path": " C:\\Program Files\\App\\app.exe ", "args": "--x", "wait": True, "waitSeconds": 9999},
            {"type": "screen_click", "x": "120", "y": 340, "button": "double"},
            {"type": "screen_click", "x": 1, "y": 2, "button": "이상한값"},
            {"type": "type_text", "text": "홍길동", "secretRef": "kb_pw", "intervalMs": 0},
            {"type": "key_press", "keys": "Ctrl+S"},
            {"type": "open_url", "url": " https://a.com ", "mode": "weird"},
            {"type": "download_url", "url": "https://a.com/x.xlsx", "filename": "x.xlsx"},
            {"type": "browser_bookmark", "title": " 카카오 ", "url": "https://b.com", "waitDoneMs": 120000},
            {"type": "browser_steps", "steps": [{"type": "click", "selector": "#a"}, {"type": "nope"}], "keepCurrentPage": False},
            {"type": "wait_for_login", "timeoutMs": 120000, "selector": "#main"},
            {"type": "wait", "ms": 1500},
            {"type": "launch_app", "path": "x", "enabled": False},
            {"type": "이상한타입"},
        ]
    )
    assert [s["type"] for s in steps] == [
        "launch_app", "screen_click", "screen_click", "type_text", "key_press", "open_url",
        "download_url", "browser_bookmark", "browser_steps", "wait_for_login", "wait", "launch_app",
    ]
    assert steps[0]["path"] == "C:\\Program Files\\App\\app.exe"
    assert steps[0]["waitSeconds"] == 600, "대기 초 상한"
    assert steps[1]["x"] == 120 and steps[1]["button"] == "double"
    assert steps[2]["button"] == "left", "모르는 클릭 종류는 좌클릭"
    assert steps[3]["secretRef"] == "kb_pw" and steps[3]["text"] == "홍길동"
    assert steps[5]["mode"] == "current"
    assert steps[8]["steps"][0]["type"] == "click" and len(steps[8]["steps"]) == 1
    assert steps[8]["keepCurrentPage"] is False
    assert steps[8]["timeoutSeconds"] == 600
    assert steps[9]["timeoutMs"] == 120000
    assert steps[11].get("enabled") is False


def test_export_excludes_secret_values(store):
    from app.store import normalize_task

    task = normalize_task(
        {
            "name": "비번",
            "mode": "steps",
            "steps": [
                {"type": "type_text", "text": "plain-text-password", "secretRef": "kb_pw"},
                {"type": "fill", "selector": "#pw", "value": "visible", "secret": True},
            ],
        }
    )
    store.add(task)
    payload = store.export_payload()
    exported = payload["tasks"][0]["steps"]
    assert "plain-text-password" not in json.dumps(payload, ensure_ascii=False)
    assert exported[0]["secretRef"] == "kb_pw"
    assert "text" not in exported[0]
    assert exported[1]["value"] == ""
    assert payload["secretsIncluded"] is False


def test_settings_bridge_defaults(store):
    settings = store.settings
    assert settings["bridgeEnabled"] is True
    assert settings["bridgePort"] == 17891
    updated = store.update_settings({"bridgePort": 19000, "bridgeEnabled": False})
    assert updated["bridgePort"] == 19000
    assert updated["bridgeEnabled"] is False
    clamped = store.update_settings({"bridgePort": 80})
    assert clamped["bridgePort"] == 1024, "낮은 포트는 최소값으로"


# ---------------------------------------------------------------- 비밀번호

def test_secrets_roundtrip():
    from app.secrets import SecretStore

    store = SecretStore()
    assert store.list() == []
    info = store.set("kb_pw", "1234")
    assert info["hasValue"] is True
    assert store.has("kb_pw")
    assert store.read("kb_pw") == "1234"
    listed = store.list()
    assert listed[0]["name"] == "kb_pw"
    assert "cipher" not in listed[0] and "1234" not in json.dumps(listed)
    assert store.delete("kb_pw") is True
    assert store.delete("kb_pw") is False
    with pytest.raises(RuntimeError):
        store.read("kb_pw")
    with pytest.raises(ValueError):
        store.set("", "x")


def test_secrets_file_does_not_store_plaintext():
    from app.secrets import SecretStore

    store = SecretStore()
    store.set("pw", "super-secret-value")
    raw = store.path.read_text(encoding="utf-8")
    assert "super-secret-value" not in raw


# ---------------------------------------------------------------- 템플릿

def test_templates_present_and_safe():
    from app.templates import get_template, list_templates
    from app.store import normalize_steps

    items = list_templates()
    assert {item["id"] for item in items} >= {"kb-bank-excel", "kakao-bookmark"}
    kb = get_template("kb-bank-excel")
    steps = normalize_steps(kb["task"]["steps"])
    assert steps, "KB 템플릿 단계가 있어야 함"
    kinds = [s["type"] for s in steps]
    assert "open_url" in kinds and "wait_for_login" in kinds and "browser_steps" in kinds
    # 빈칸은 꺼 둔 단계로 들어와 실수로 0,0 클릭이 실행되지 않는다.
    for step in steps:
        if step["type"] in ("screen_click", "type_text"):
            assert step.get("enabled") is False, f"{step['type']} 자리표시자는 기본 꺼짐"
    for step in steps:
        if step["type"] == "browser_steps":
            assert step["steps"] == []


# ---------------------------------------------------------------- 브리지

def test_bridge_http_roundtrip():
    from app.bridge import BridgeServer
    from tests.conftest import free_port

    port = free_port()
    bridge = BridgeServer(port=port)
    assert bridge.start()
    try:
        base = f"http://127.0.0.1:{port}"
        status, payload = http(f"{base}/api/bridge/ping")
        assert status == 200 and payload["ok"] and payload["enabled"]
        assert payload["extensionConnected"] is False

        # 확장 없이 보내면 친절한 오류
        result = bridge.send("ping", {}, timeout=2)
        assert result["status"] == "error"
        assert "확장" in result["message"]

        # 다른 사이트 Origin 은 거부
        status, payload = http(
            f"{base}/api/bridge/hello", "POST", {"id": "x"}, origin="https://evil.example"
        )
        assert status == 403

        # 확장 흉내: hello → next → result
        status, payload = http(
            f"{base}/api/bridge/hello",
            "POST",
            {"client": "wony-auto-extension", "id": "ext123", "version": "2.0.0"},
            origin="chrome-extension://abcdefghijklmnop",
        )
        assert status == 200 and payload["ok"]
        assert bridge.connected()

        seen = {}

        def fake_extension():
            status, payload = http(f"{base}/api/bridge/next?wait=5", origin="chrome-extension://abc")
            assert status == 200
            seen["command"] = payload.get("command")
            command = payload.get("command") or {}
            http(
                f"{base}/api/bridge/log",
                "POST",
                {"id": command.get("id"), "lines": ["[1/2] click #a", "✔ click"]},
                origin="chrome-extension://abc",
            )
            http(
                f"{base}/api/bridge/result",
                "POST",
                {"id": command.get("id"), "status": "success", "message": "2단계를 모두 실행했습니다", "downloads": ["C:/x.xlsx"]},
                origin="chrome-extension://abc",
            )

        thread = threading.Thread(target=fake_extension, daemon=True)
        thread.start()
        result = bridge.send("run_web_steps", {"steps": [{"type": "click", "selector": "#a"}], "taskName": "테스트"}, timeout=15)
        thread.join(timeout=5)
        assert seen["command"]["action"] == "run_web_steps"
        assert seen["command"]["params"]["steps"][0]["selector"] == "#a"
        assert result["status"] == "success"
        assert result["downloads"] == ["C:/x.xlsx"]
        assert any("click" in line for line in result["logs"])

        status, payload = http(f"{base}/api/bridge/status")
        assert payload["extensionConnected"] is True
        assert payload["extension"]["id"] == "ext123"
    finally:
        bridge.stop()


def test_bridge_long_poll_returns_empty():
    from app.bridge import BridgeServer
    from tests.conftest import free_port

    port = free_port()
    bridge = BridgeServer(port=port)
    bridge.start()
    try:
        started = time.time()
        status, payload = http(f"http://127.0.0.1:{port}/api/bridge/next?wait=1", origin="chrome-extension://abc", timeout=10)
        elapsed = time.time() - started
        assert status == 200 and payload["command"] is None
        assert 0.7 <= elapsed <= 6, f"길게 기다려야 함 ({elapsed})"
    finally:
        bridge.stop()


# ---------------------------------------------------------------- PC 단계 실행

def test_engine_needs_playwright_rules():
    from app.engine import Engine
    from app.store import Store

    engine = Engine(Store())
    assert engine._needs_playwright({"mode": "script", "steps": []}) is True
    assert engine._needs_playwright({"mode": "steps", "steps": [{"type": "click"}]}) is True
    assert engine._needs_playwright({"mode": "steps", "steps": [{"type": "wait"}, {"type": "browser_bookmark"}]}) is False
    engine.shutdown()


def test_desktop_steps_execute(osauto_calls=None):
    from app.engine import Engine
    from app.store import Store
    from app import osauto

    calls = []
    engine = Engine(Store())
    try:
        import app.engine as engine_mod

        original = {
            "launch_app": engine_mod.osauto.launch_app,
            "screen_click": engine_mod.osauto.screen_click,
            "type_text": engine_mod.osauto.type_text,
            "press_keys": engine_mod.osauto.press_keys,
        }
        engine_mod.osauto.launch_app = lambda path, args="", cwd="", wait=False, wait_seconds=20: calls.append(("launch", path)) or {"ok": True, "pid": 1, "message": f"실행했습니다: {path}"}
        engine_mod.osauto.screen_click = lambda x, y, button="left": calls.append(("click", x, y, button)) or {"ok": True}
        engine_mod.osauto.type_text = lambda text, interval_ms=12: calls.append(("type", text)) or {"ok": True}
        engine_mod.osauto.press_keys = lambda keys: calls.append(("keys", keys)) or {"ok": True}
        engine.secrets.set("pw", "secret-123")
        task = {
            "name": "PC 단계",
            "mode": "steps",
            "timeoutSeconds": 30,
            "steps": [
                {"type": "launch_app", "path": "C:\\App\\a.exe"},
                {"type": "screen_click", "x": 100, "y": 200, "button": "left"},
                {"type": "type_text", "secretRef": "pw"},
                {"type": "key_press", "keys": "Enter"},
                {"type": "wait", "ms": 50},
                {"type": "screen_click", "x": 0, "y": 0},
            ],
        }
        result = engine._run_desktop_steps(task)
        assert result["status"] == "error", "0,0 클릭은 실패해야 함"
        assert "좌표" in result["message"]
        assert ("launch", "C:\\App\\a.exe") in calls
        assert ("click", 100, 200, "left") in calls
        assert ("type", "secret-123") in calls
        assert ("keys", "Enter") in calls
    finally:
        for name, fn in original.items():
            setattr(engine_mod.osauto, name, fn)
        engine.shutdown()


def test_desktop_steps_skip_disabled():
    from app.engine import Engine
    from app.store import Store

    engine = Engine(Store())
    try:
        result = engine._run_desktop_steps(
            {"name": "skip", "mode": "steps", "timeoutSeconds": 10, "steps": [{"type": "wait", "ms": 10, "enabled": False}]}
        )
        assert result["status"] == "error", "모든 단계가 꺼져 있으면 실행할 단계가 없음"
        assert "단계가 없습니다" in result["message"]
    finally:
        engine.shutdown()


def test_download_url_saves_file(tmp_path):
    import http.server
    import socketserver

    from app.engine import Engine
    from app.store import Store

    payload = b"col1,col2\n1,2\n"
    root = tmp_path / "www"
    root.mkdir()
    (root / "report.csv").write_bytes(payload)

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(root), **kwargs)

        def log_message(self, *args):
            return

    with socketserver.TCPServer(("127.0.0.1", 0), Handler) as httpd:
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        store = Store()
        store.update_settings({"defaultDownloadDir": str(tmp_path / "dl")})
        engine = Engine(store)
        try:
            task = {"name": "다운로드", "id": "t1"}
            engine._download_dir = engine.download_dir_for(task)
            outcome = engine._download_url(task, {"url": f"http://127.0.0.1:{port}/report.csv", "filename": "report.csv"})
            saved = Path(outcome["path"])
            assert saved.exists() and saved.read_bytes() == payload
            assert engine._saved_downloads == [str(saved)]
        finally:
            engine.shutdown()
            httpd.shutdown()


def test_browser_step_without_extension_errors():
    from app.engine import Engine
    from app.store import Store

    engine = Engine(Store())  # 브리지 시작 안 함
    try:
        result = engine._run_desktop_steps(
            {
                "name": "북마크",
                "mode": "steps",
                "timeoutSeconds": 20,
                "steps": [{"type": "browser_bookmark", "title": "카카오 상담 백업"}],
            }
        )
        assert result["status"] == "error"
        assert "확장" in result["message"] or "브리지" in result["message"]
    finally:
        engine.shutdown()


# ---------------------------------------------------------------- API

def test_api_templates_and_new_task(server, store):
    status, payload = call(server, "/api/templates")
    assert status == 200 and len(payload["templates"]) >= 2

    status, payload = call(server, "/api/templates/kb-bank-excel", "POST")
    assert status == 200 and payload["task"]["name"].startswith("KB")
    assert len(store.tasks()) == 1

    status, payload = call(server, "/api/templates/nope", "POST")
    assert status == 404


def test_api_pointer(server):
    status, payload = call(server, "/api/pointer")
    assert status == 200
    assert "ok" in payload
    if not payload["ok"]:
        assert payload.get("message")


def test_api_secrets(server):
    status, payload = call(server, "/api/secrets")
    assert status == 200 and payload["items"] == []

    status, payload = call(server, "/api/secrets", "POST", {"name": "kb_pw", "value": "1234"})
    assert status == 200 and payload["item"]["hasValue"] is True
    assert "1234" not in json.dumps(payload, ensure_ascii=False)

    status, payload = call(server, "/api/secrets", "POST", {"name": "", "value": "x"})
    assert status == 400

    status, payload = call(server, "/api/secrets/kb_pw", "DELETE")
    assert status == 200 and payload["items"] == []

    # 한글 이름도 경로 인코딩으로 삭제할 수 있어야 한다.
    status, payload = call(server, "/api/secrets", "POST", {"name": "국민은행계좌비번", "value": "1234"})
    assert status == 200 and payload["item"]["name"] == "국민은행계좌비번"
    status, payload = call(server, "/api/secrets/%EA%B5%AD%EB%AF%BC%EC%9D%80%ED%96%89%EA%B3%84%EC%A2%8C%EB%B9%84%EB%B2%88", "DELETE")
    assert status == 200 and payload["items"] == []


def test_api_bridge_status_and_test(server):
    status, payload = call(server, "/api/bridge/status")
    assert status == 200 and payload["bridge"]["enabled"] is True
    assert payload["bridge"]["address"].startswith("http://127.0.0.1:")

    status, payload = call(server, "/api/bridge/test", "POST")
    assert status == 409, "확장이 없으면 409"
    assert "확장" in payload["message"]


def test_settings_port_change_restarts_bridge(server):
    from tests.conftest import free_port

    port = free_port()
    status, payload = call(server, "/api/settings", "POST", {"bridgePort": port})
    assert status == 200
    assert payload["bridge"]["port"] == port
    assert payload["bridge"]["enabled"] is True
