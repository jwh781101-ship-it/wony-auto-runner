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


def key_steps(*keys):
    return [{"type": "key_press", "keys": key} for key in keys]


def test_run_from_step_over_http(server, store):
    """POST /api/tasks/<id>/run + start_step → 그 단계부터 끝까지."""
    status, created = call(
        server, "/api/tasks", "POST", {"name": "부분 실행", "steps": key_steps("A", "B", "C")}
    )
    task_id = created["task"]["id"]
    before = len(server.engine.backend.calls)
    status, payload = call(server, f"/api/tasks/{task_id}/run", "POST", {"start_step": 2})
    assert status == 200
    assert payload["ok"] is True
    assert payload["scope"] == {"mode": "range", "start": 2, "end": 3}
    assert payload["scopeText"] == "2번 단계부터 끝까지"
    assert "2번 단계부터 끝까지" in payload["message"]

    finished = wait_until(lambda: (store.get(task_id).get("lastRun") or {}).get("status"))
    assert finished == "success"
    keys = [c[1] for c in server.engine.backend.calls[before:] if c[0] == "keys"]
    assert keys == ["B", "C"]
    record = store.get(task_id)["lastRun"]
    assert record["scopeText"] == "2번 단계부터 끝까지"
    assert "2번 단계부터 끝까지 2개 단계" in record["message"]


def test_run_single_step_over_http(server, store):
    status, created = call(
        server, "/api/tasks", "POST", {"name": "한 단계", "steps": key_steps("A", "B", "C")}
    )
    task_id = created["task"]["id"]
    before = len(server.engine.backend.calls)
    status, payload = call(server, f"/api/tasks/{task_id}/run", "POST", {"single_step": 3})
    assert status == 200 and payload["scope"] == {"mode": "single", "start": 3, "end": 3}
    assert payload["scopeText"] == "3번 단계만"
    finished = wait_until(lambda: (store.get(task_id).get("lastRun") or {}).get("status"))
    assert finished == "success"
    keys = [c[1] for c in server.engine.backend.calls[before:] if c[0] == "keys"]
    assert keys == ["C"]
    record = store.get(task_id)["lastRun"]
    assert record["message"] == "3번 단계 하나만 실행했습니다."
    status, runs = call(server, f"/api/tasks/{task_id}/runs")
    assert runs["runs"][0]["scopeText"] == "3번 단계만"


def test_run_with_no_step_options_is_full_run(server, store):
    status, created = call(
        server, "/api/tasks", "POST", {"name": "전체 실행", "steps": key_steps("A", "B")}
    )
    task_id = created["task"]["id"]
    status, payload = call(server, f"/api/tasks/{task_id}/run", "POST")
    assert status == 200
    assert payload["scope"] is None and payload["scopeText"] == ""
    finished = wait_until(lambda: (store.get(task_id).get("lastRun") or {}).get("status"))
    assert finished == "success"
    assert store.get(task_id)["lastRun"]["message"] == "2개 단계를 실행했습니다."


def test_run_rejects_bad_step_numbers(server, store):
    status, created = call(
        server,
        "/api/tasks",
        "POST",
        {"name": "잘못된 번호", "steps": key_steps("A", "B")},
    )
    task_id = created["task"]["id"]
    status, payload = call(server, f"/api/tasks/{task_id}/run", "POST", {"start_step": 7})
    assert status == 400
    assert payload["ok"] is False and "1~2" in payload["message"]

    status, payload = call(server, f"/api/tasks/{task_id}/run", "POST", {"single_step": 0})
    assert status == 400 and "1~2" in payload["message"]

    status, payload = call(
        server, f"/api/tasks/{task_id}/run", "POST", {"start_step": 1, "single_step": 1}
    )
    assert status == 400 and "함께" in payload["message"]

    # 잘못된 요청은 실행 기록도, 대기줄도 건드리지 않는다.
    assert store.get(task_id).get("lastRun") is None
    assert not server.engine.pending


def test_run_from_disabled_step_is_rejected(server, store):
    status, created = call(
        server,
        "/api/tasks",
        "POST",
        {
            "name": "꺼진 단계",
            "steps": [
                {"type": "key_press", "keys": "A"},
                {"type": "key_press", "keys": "B", "enabled": False},
            ],
        },
    )
    task_id = created["task"]["id"]
    status, payload = call(server, f"/api/tasks/{task_id}/run", "POST", {"single_step": 2})
    assert status == 400 and "꺼져" in payload["message"]
    assert store.get(task_id).get("lastRun") is None


def test_step_partial_run_ui_is_wired(server):
    base = f"http://127.0.0.1:{server.port}"
    with urllib.request.urlopen(f"{base}/", timeout=10) as response:
        html = response.read().decode("utf-8")
    with urllib.request.urlopen(f"{base}/app.js", timeout=10) as response:
        js = response.read().decode("utf-8")
    with urllib.request.urlopen(f"{base}/styles.css", timeout=10) as response:
        css = response.read().decode("utf-8")
    # 작업 카드의 [▶ 단계 골라 실행] 칩과 [⋯] 메뉴 → 선택 창
    assert 'id="stepRunModal"' in html and 'id="stepRunList"' in html
    assert "▶ 단계 골라 실행" in js
    assert "mini-step step-pick" in js
    assert "▶ 여기서부터 실행" in js and "⚡ 이 단계만 실행" in js
    # 편집 창 단계 카드에도 같은 두 버튼이 있고, 저장 전에는 눌리지 않는다.
    assert 'data-act="run-from"' in js and 'data-act="run-only"' in js
    assert "저장하면 이 단계부터 / 하나만 실행할 수 있어요" in js
    # 저장하지 않은 수정이 있으면 먼저 저장한 뒤 실행한다.
    assert "저장하고 ${where} 실행할까요?" in js
    assert "start_step" in js and "single_step" in js
    # 첨부 exe 에만 있던 '위치 찍기 대기 시간' 선택도 함께 들어 있다.
    assert "data-pick-delay" in js and "PICK_DELAYS" in js and "S.pickDelay" in js
    assert "버튼을 누른 뒤 선택한 시간 안에" in js
    assert "대기 시간을 고르고" in html
    # 실행 중 표시·실행 기록에 범위가 보인다.
    assert 'id="runScope"' in html and "current.scopeText" in js
    assert "run-scope-tag" in js
    assert ".step-run-row" in css and ".step-run-bar" in css and ".run-scope" in css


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


# ------------------------------------------------------------------ v3.1.0 녹화
class FakeHook:
    """Windows 없이 녹화 API 를 검증하는 가짜 전역 훅."""

    def __init__(self, compiler, on_finish=None):
        self.compiler = compiler
        self.on_finish = on_finish
        self.started = False
        self.stopped = False

    def start(self):
        self.started = True
        return True

    def stop(self):
        self.stopped = True


def test_record_api_roundtrip(server):
    """ 녹화 시작 → 클릭·글자·Enter 기록 → 중지 → 단계 반환."""
    from app.recorder import Recorder

    server.recorder = Recorder(backend=server.engine.backend, hook_factory=FakeHook)
    status, started = call(
        server,
        "/api/record/start",
        "POST",
        {"url": "bank.example", "browser": "auto", "recordWaits": False},
    )
    assert status == 200
    assert started["ok"] is True
    assert started["active"] is True
    assert started["session"] == 1
    assert ("url", "https://bank.example", "auto", "") in server.engine.backend.calls
    hook = server.recorder.hook
    assert hook is not None and hook.started is True

    hook.compiler.click(640, 480, "left", "국민은행 - Chrome")
    hook.compiler.char("1234")
    hook.compiler.key("Enter")

    status, live = call(server, "/api/record/status")
    assert status == 200
    assert live["active"] is True
    assert live["stepCount"] >= 2

    status, state = call(server, "/api/state")
    assert status == 200
    assert state["recorder"]["active"] is True
    assert state["recorder"]["session"] == 1

    status, stopped = call(server, "/api/record/stop", "POST")
    assert status == 200
    assert stopped["ok"] is True
    assert hook.stopped is True
    types = [step["type"] for step in stopped["steps"]]
    assert types == ["open_url", "screen_click", "type_text", "key_press"]
    assert stopped["steps"][0]["url"] == "https://bank.example"
    assert stopped["steps"][1]["description"] == "Chrome에서 (640, 480) 클릭"
    assert stopped["steps"][3]["keys"] == "Enter"

    status, after = call(server, "/api/state")
    assert after["recorder"]["active"] is False
    assert after["recorder"]["finished"] is True
    assert len(after["recorder"]["steps"]) == 4


def test_record_api_rejects_second_start(server):
    from app.recorder import Recorder

    server.recorder = Recorder(backend=server.engine.backend, hook_factory=FakeHook)
    assert call(server, "/api/record/start", "POST", {})[1]["ok"] is True
    status, again = call(server, "/api/record/start", "POST", {})
    assert status == 200
    assert again["ok"] is False
    assert "이미 녹화 중" in again["message"]
    call(server, "/api/record/stop", "POST")


def test_record_api_keeps_append_flag(server):
    from app.recorder import Recorder

    server.recorder = Recorder(backend=server.engine.backend, hook_factory=FakeHook)
    status, started = call(server, "/api/record/start", "POST", {"append": True})
    assert started["ok"] is True
    assert started["append"] is True
    status, stopped = call(server, "/api/record/stop", "POST")
    assert stopped["append"] is True


def test_record_steps_save_as_one_task(server, store):
    """녹화 결과를 그대로 POST /api/tasks 하면 하나의 작업으로 저장된다."""
    from app.recorder import Recorder

    server.recorder = Recorder(backend=server.engine.backend, hook_factory=FakeHook)
    call(server, "/api/record/start", "POST", {"url": "https://example.com"})
    server.recorder.hook.compiler.click(10, 20, "left", "Chrome")
    server.recorder.hook.compiler.char("검색어")
    status, stopped = call(server, "/api/record/stop", "POST")
    status, created = call(
        server, "/api/tasks", "POST", {"name": "녹화 작업", "steps": stopped["steps"]}
    )
    assert status == 200
    task = created["task"]
    assert [step["type"] for step in task["steps"]] == ["open_url", "screen_click", "type_text"]
    assert store.get(task["id"])["name"] == "녹화 작업"


def test_dashboard_has_record_buttons_and_modal(server):
    base = f"http://127.0.0.1:{server.port}"
    with urllib.request.urlopen(f"{base}/", timeout=10) as response:
        html = response.read().decode("utf-8")
    with urllib.request.urlopen(f"{base}/app.js", timeout=10) as response:
        js = response.read().decode("utf-8")
    with urllib.request.urlopen(f"{base}/styles.css", timeout=10) as response:
        css = response.read().decode("utf-8")
    assert "btnRecord" in html and "btnRecord2" in html and "btnRecordAdd" in html
    assert "🔴 녹화로 만들기" in html and "🔴 녹화해서 추가" in html
    assert 'id="recordModal"' in html and 'id="recordBar"' in html
    assert "시작할 인터넷 주소" in html and 'id="rWaits"' in html
    assert "[F9]" in html and "녹화 끝내기" in html
    assert "/api/record/start" in js and "/api/record/stop" in js
    assert "syncRecorder" in js and "applyRecorded" in js
    assert ".record-bar" in css and ".record-dot" in css


def test_editor_modal_never_closes_on_backdrop_and_warns_on_dirty(server):
    """편집·설정·녹화 창은 바깥 클릭으로 닫히지 않고, 수정 뒤 닫으면 한 번 확인한다."""
    with urllib.request.urlopen(f"http://127.0.0.1:{server.port}/app.js", timeout=10) as response:
        js = response.read().decode("utf-8")
    # 예전의 '모든 모달 바깥 클릭 닫기' 코드는 사라졌다.
    assert "if (event.target.classList.contains('modal')) closeModal(event.target.id);" not in js
    assert "const BACKDROP_CLOSE = new Set(['howModal']);" in js
    assert "requestClose" in js
    assert "저장하지 않은 변경 사항이 있습니다. 닫을까요?" in js
    assert "S.editorDirty" in js and "markDirty()" in js
    # 닫기 단추·Escape 모두 requestClose 를 거친다.
    assert "if (closer) requestClose(closer.dataset.close);" in js
    assert "if (open) requestClose(open.id);" in js


def test_selective_export_filters_tasks(server, store):
    t1 = store.add({"name": "작업 하나", "steps": [{"type": "wait", "ms": 1000}]})
    t2 = store.add({"name": "작업 둘", "steps": [{"type": "wait", "ms": 2000}]})
    status, payload = call(server, f"/api/export?ids={t2['id']}")
    assert status == 200
    assert [t["id"] for t in payload["tasks"]] == [t2["id"]]
    status_all, payload_all = call(server, "/api/export")
    assert status_all == 200
    assert {t["id"] for t in payload_all["tasks"]} >= {t1["id"], t2["id"]}

