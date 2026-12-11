import json
import time
import urllib.error
import urllib.request

import pytest


def call(server, path, method="GET", body=None, token=True, raw=None):
    url = f"http://127.0.0.1:{server.port}{path}"
    data = None
    headers = {}
    if raw is not None:
        data = raw.encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["X-Wony-Token"] = server.token
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def wait_until(predicate, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    return predicate()


def test_health_needs_no_token(server):
    status, payload = call(server, "/api/health", token=False)
    assert status == 200
    assert payload["ok"] is True
    assert payload["app"] == "WonyAutoRunner"
    from app.version import VERSION

    assert payload["version"] == VERSION


def test_api_requires_token(server):
    status, payload = call(server, "/api/state", token=False)
    assert status == 401
    assert payload["ok"] is False


def test_dashboard_html_injects_token_and_is_simple(server):
    with urllib.request.urlopen(f"http://127.0.0.1:{server.port}/", timeout=10) as response:
        text = response.read().decode("utf-8")
    assert "__WONY_TOKEN__" not in text
    assert server.token in text
    assert "WonyAutoRunner" in text
    # 어려운 개발자 용어가 화면에 남아 있지 않다.
    for word in ("CSS 선택자", "북마클릿", "확장 연결", "17891", "Playwright"):
        assert word not in text


def test_state_lists_tasks(server, store):
    store.add({"name": "조회 작업", "steps": [{"type": "open_url", "url": "https://bank.example"}]})
    status, payload = call(server, "/api/state")
    assert status == 200
    assert len(payload["tasks"]) == 1
    assert payload["tasks"][0]["scheduleText"] == "수동 실행만"
    assert "nextRunText" in payload["tasks"][0]
    assert payload["engine"]["backend"] == "fake"


def test_task_crud_over_http(server, store):
    status, created = call(
        server,
        "/api/tasks",
        "POST",
        {"name": "은행 조회", "steps": [{"type": "open_url", "url": "https://bank.example"}]},
    )
    assert status == 200
    task_id = created["task"]["id"]
    assert created["task"]["steps"][0]["url"] == "https://bank.example"

    status, patched = call(server, f"/api/tasks/{task_id}", "PUT", {"name": "은행 조회2"})
    assert status == 200
    assert patched["task"]["name"] == "은행 조회2"

    status, toggled = call(server, f"/api/tasks/{task_id}/toggle", "POST")
    assert toggled["task"]["enabled"] is False

    status, moved = call(server, f"/api/tasks/{task_id}/move", "POST", {"delta": 0})
    assert status == 200 and moved["ok"]

    status, dup = call(server, f"/api/tasks/{task_id}/duplicate", "POST")
    assert dup["task"]["enabled"] is False
    assert dup["task"]["name"].endswith("(복사)")

    status, deleted = call(server, f"/api/tasks/{task_id}", "DELETE")
    assert status == 200 and deleted["ok"]


def test_templates_create_task(server):
    status, listing = call(server, "/api/templates")
    assert status == 200 and len(listing["templates"]) >= 2
    status, created = call(server, "/api/templates/kakao-bookmark-example", "POST")
    assert status == 200
    task = created["task"]
    assert "카카오" in task["name"]
    assert task["steps"][0]["type"] == "open_url"


def test_chrome_profiles_endpoint(server, monkeypatch):
    from app import chrome

    payload = {
        "ok": True,
        "profiles": [
            {
                "browser": "chrome",
                "browserLabel": "Chrome",
                "dir": "Profile 1",
                "name": "노조 계정",
                "email": "jwh1101@naver.com",
                "label": "노조 계정 (jwh1101@naver.com)",
                "value": "chrome|Profile 1",
            }
        ],
        "sources": [{"browser": "chrome", "label": "Chrome", "found": True, "path": "x", "count": 1}],
        "executables": {"chrome": "C:/Chrome/chrome.exe"},
        "platform": "win32",
        "message": "브라우저 프로필 1개를 찾았습니다.",
    }
    monkeypatch.setattr(chrome, "list_profiles", lambda *a, **k: payload)
    status, body = call(server, "/api/chrome-profiles")
    assert status == 200
    assert body["profiles"][0]["value"] == "chrome|Profile 1"
    assert body["executables"]["chrome"].endswith("chrome.exe")


def test_chrome_profiles_endpoint_survives_errors(server, monkeypatch):
    from app import chrome

    def boom(*args, **kwargs):
        raise OSError("Local State 잠김")

    monkeypatch.setattr(chrome, "list_profiles", boom)
    status, body = call(server, "/api/chrome-profiles")
    assert status == 200
    assert body["ok"] is False
    assert body["profiles"] == []
    assert "잠김" in body["message"]


def test_pointer_and_windows_use_backend(server):
    status, pointer = call(server, "/api/pointer?thumb=1")
    assert status == 200 and pointer["ok"] is True
    assert pointer["x"] == 120 and pointer["y"] == 340
    assert pointer["thumb"].startswith("data:image/png;base64,")
    status, windows = call(server, "/api/windows")
    assert status == 200 and len(windows["windows"]) == 2


def test_secrets_are_write_only(server, engine):
    status, payload = call(server, "/api/secrets", "POST", {"name": "kb_pw", "value": "비밀-1234"})
    assert status == 200 and payload["item"]["hasValue"] is True
    status, listing = call(server, "/api/secrets")
    raw = json.dumps(listing, ensure_ascii=False)
    assert "비밀-1234" not in raw
    assert listing["items"][0]["name"] == "kb_pw"
    assert engine.secrets.read("kb_pw") == "비밀-1234"
    status, deleted = call(server, "/api/secrets/kb_pw", "DELETE")
    assert status == 200 and deleted["ok"]


def test_run_task_and_read_runs(server, store):
    status, created = call(
        server,
        "/api/tasks",
        "POST",
        {"name": "대기 실행", "steps": [{"type": "wait", "ms": 50}]},
    )
    task_id = created["task"]["id"]
    status, _ = call(server, f"/api/tasks/{task_id}/run", "POST")
    assert status == 200
    finished = wait_until(lambda: (store.get(task_id).get("lastRun") or {}).get("status"))
    assert finished == "success"
    status, runs = call(server, f"/api/tasks/{task_id}/runs")
    assert status == 200 and runs["runs"][0]["status"] == "success"


def test_pause_and_continue_over_http(server, store):
    status, created = call(
        server,
        "/api/tasks",
        "POST",
        {"name": "일시정지", "steps": [{"type": "pause", "message": "계속", "timeoutSec": 30}]},
    )
    task_id = created["task"]["id"]
    call(server, f"/api/tasks/{task_id}/run", "POST")
    assert wait_until(lambda: call(server, "/api/state")[1]["engine"]["pause"]["active"])
    status, _ = call(server, "/api/pause/continue", "POST")
    assert status == 200
    assert wait_until(lambda: (store.get(task_id).get("lastRun") or {}).get("status")) == "success"


def test_stop_returns_message(server, store):
    status, created = call(
        server, "/api/tasks", "POST", {"name": "긴 대기", "steps": [{"type": "wait", "ms": 8000}]}
    )
    task_id = created["task"]["id"]
    call(server, f"/api/tasks/{task_id}/run", "POST")
    assert wait_until(lambda: call(server, "/api/state")[1]["engine"]["current"])
    status, payload = call(server, "/api/stop", "POST")
    assert status == 200 and payload["ok"] is True
    assert wait_until(lambda: (store.get(task_id).get("lastRun") or {}).get("status")) == "stopped"


def test_import_and_export(server, store):
    store.add({"name": "A", "steps": [{"type": "open_url", "url": "https://a.example"}]})
    with urllib.request.urlopen(
        urllib.request.Request(
            f"http://127.0.0.1:{server.port}/api/export", headers={"X-Wony-Token": server.token}
        ),
        timeout=10,
    ) as response:
        exported = json.loads(response.read().decode("utf-8"))
    assert len(exported["tasks"]) == 1

    status, payload = call(server, "/api/import", "POST", raw=json.dumps(exported))
    assert status == 200
    assert len(payload["added"]) == 1
    assert len(store.tasks()) == 2


def test_import_bad_json(server):
    status, payload = call(server, "/api/import", "POST", raw="{not json")
    assert status == 400
    assert payload["ok"] is False


def test_unknown_route(server):
    status, payload = call(server, "/api/nope")
    assert status == 404


def test_settings_endpoint(server, store):
    status, payload = call(server, "/api/settings", "POST", {"graceMinutes": 30, "autostart": False})
    assert status == 200
    assert payload["settings"]["graceMinutes"] == 30
    assert store.settings["graceMinutes"] == 30


def test_host_header_is_checked(server):
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.port}/api/health", headers={"Host": "evil.example"}
    )
    with pytest.raises(urllib.error.HTTPError) as info:
        urllib.request.urlopen(request, timeout=5)
    assert info.value.code == 403


def test_editor_supports_drag_reorder_and_between_insert(server):
    """편집기 화면에 드래그 순서 변경·사이 추가 장치가 실제로 실려 있는지 확인한다."""
    base = f"http://127.0.0.1:{server.port}"
    with urllib.request.urlopen(f"{base}/app.js", timeout=10) as response:
        js = response.read().decode("utf-8")
    with urllib.request.urlopen(f"{base}/styles.css", timeout=10) as response:
        css = response.read().decode("utf-8")
    assert "onStepDragStart" in js and "onStepDrop" in js
    assert "draggable=\"true\"" in js
    assert "step-insert" in js and "insert-men" in js
    assert "＋ 여기에 단계 추가" in js
    assert "drop-before" in css and "insert-menu" in css
