import json

from app.store import Store, normalize_steps, normalize_task


def test_add_update_delete(store):
    task = store.add({"name": "테스트", "startUrl": "https://example.com"})
    assert task["id"].startswith("t")
    assert task["mode"] == "script"

    updated = store.update(task["id"], {"name": "이름 변경", "schedule": {"type": "daily", "time": "08:10"}})
    assert updated["name"] == "이름 변경"
    assert updated["schedule"]["time"] == "08:10"
    assert store.get(task["id"])["name"] == "이름 변경"

    assert store.delete(task["id"]) is True
    assert store.get(task["id"]) is None


def test_task_defaults_and_clamps():
    task = normalize_task(
        {
            "name": "  ",
            "mode": "이상한값",
            "timeoutSeconds": 999999,
            "settleSeconds": 1,
            "windowMode": "?",
            "loginTimeoutMin": 99,
        }
    )
    assert task["name"] == "이름 없는 작업"
    assert task["mode"] == "script"
    assert task["timeoutSeconds"] == 7200
    assert task["settleSeconds"] == 3
    assert task["windowMode"] == "visible"
    assert task["loginTimeoutMin"] == 60


def test_steps_keep_iframe_and_login_fields():
    steps = normalize_steps(
        [
            {"type": "click", "selector": "#a", "frameUrl": "https://bank.example/frame", "frameSelector": "#mainFrame"},
            {"type": "fill", "selector": "#id", "value": "hong", "frameUrl": "https://bank.example/frame"},
            {"type": "wait_for_login", "selector": ".account", "url": "/main.do", "timeoutMs": 120000},
            {"type": "unknown"},
            {"type": "wait", "ms": 1500},
        ]
    )
    assert len(steps) == 4
    assert steps[0]["frameUrl"] == "https://bank.example/frame"
    assert steps[0]["frameSelector"] == "#mainFrame"
    assert steps[1]["value"] == "hong"
    assert steps[2]["type"] == "wait_for_login"
    assert steps[2]["timeoutMs"] == 120000
    assert steps[3]["ms"] == 1500


def test_export_import_roundtrip(store):
    store.add({"name": "A", "startUrl": "https://a.example"})
    store.add({"name": "B", "mode": "steps", "steps": [{"type": "click", "selector": "#go"}]})
    payload = store.export_payload()
    assert payload["app"] == "WonyAutoRunner"
    assert len(payload["tasks"]) == 2
    assert "lastRun" not in payload["tasks"][0]

    other = Store(base=store.base.parent / "other")
    added, skipped = other.import_payload(json.loads(json.dumps(payload)))
    assert len(added) == 2
    assert skipped == []
    assert [t["name"] for t in other.tasks()] == ["A", "B"]


def test_import_single_task_and_array(store):
    added, _ = store.import_payload({"name": "하나", "startUrl": "https://x.example"})
    assert len(added) == 1
    added, _ = store.import_payload([{"name": "둘"}])
    assert len(added) == 1
    assert len(store.tasks()) == 2


def test_import_rejects_unknown_shape(store):
    import pytest

    with pytest.raises(ValueError):
        store.import_payload({"foo": "bar"})


def test_settings_update_is_bounded(store):
    settings = store.update_settings({"graceMinutes": 9999, "keepRunHistory": 1, "unknown": "x"})
    assert settings["graceMinutes"] == 720
    assert settings["keepRunHistory"] == 20
    assert "unknown" not in settings


def test_runs_are_recorded(store):
    store.record_run({"taskId": "t1", "name": "테스트", "status": "success", "ts": "2026-12-10T09:00:00"})
    rows = store.recent_runs(10)
    assert rows[0]["name"] == "테스트"
