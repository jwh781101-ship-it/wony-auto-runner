import json
import urllib.error
import urllib.request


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


def test_health_needs_no_token(server):
    status, payload = call(server, "/api/health", token=False)
    assert status == 200
    assert payload["ok"] is True
    assert payload["app"] == "WonyAutoRunner"


def test_api_requires_token(server):
    status, payload = call(server, "/api/state", token=False)
    assert status == 401
    assert payload["ok"] is False


def test_dashboard_html_injects_token(server):
    with urllib.request.urlopen(f"http://127.0.0.1:{server.port}/", timeout=10) as response:
        text = response.read().decode("utf-8")
    assert "__WONY_TOKEN__" not in text
    assert server.token in text
    assert "WonyAutoRunner" in text


def test_state_lists_tasks(server, store):
    store.add({"name": "조회 작업", "startUrl": "https://bank.example"})
    status, payload = call(server, "/api/state")
    assert status == 200
    assert len(payload["tasks"]) == 1
    assert payload["tasks"][0]["scheduleText"] == "수동 실행만"
    assert "nextRunText" in payload["tasks"][0]


def test_task_crud_over_http(server, store):
    status, created = call(server, "/api/tasks", "POST", {"name": "은행 조회", "startUrl": "bank.example"})
    assert status == 200
    task_id = created["task"]["id"]
    assert created["task"]["startUrl"] == "https://bank.example"

    status, patched = call(server, f"/api/tasks/{task_id}", "PUT", {"name": "은행 조회2"})
    assert status == 200
    assert patched["task"]["name"] == "은행 조회2"

    status, toggled = call(server, f"/api/tasks/{task_id}/toggle", "POST")
    assert toggled["task"]["enabled"] is False

    status, dup = call(server, f"/api/tasks/{task_id}/duplicate", "POST")
    assert dup["task"]["enabled"] is False
    assert dup["task"]["name"].endswith("(복사)")

    status, deleted = call(server, f"/api/tasks/{task_id}", "DELETE")
    assert status == 200 and deleted["ok"]


def test_import_and_export(server, store):
    store.add({"name": "A", "startUrl": "https://a.example"})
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
    status, payload = call(server, "/api/settings", "POST", {"graceMinutes": 30, "defaultDownloadDir": "D:/저장"})
    assert status == 200
    assert payload["settings"]["graceMinutes"] == 30
    assert payload["settings"]["defaultDownloadDir"] == "D:/저장"
