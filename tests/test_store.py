import json

import pytest

from app.store import Store, normalize_steps, normalize_task


def test_normalize_v3_steps_and_bounds():
    steps = normalize_steps(
        [
            {"type": "open_url", "url": "naver.com"},
            {"type": "focus_window", "window": " Chrome ", "maximize": False},
            {"type": "screen_click", "x": "120", "y": 340, "button": "double"},
            {"type": "screen_click", "x": 1, "y": 2, "button": "이상한값"},
            {"type": "type_text", "text": "홍길동", "secretRef": "kb_pw", "method": "type"},
            {"type": "key_press", "keys": "Ctrl+S"},
            {"type": "wait", "seconds": 2.5},
            {"type": "pause", "message": "로그인 후 계속", "timeoutSec": 999999},
            {"type": "launch_app", "path": ' "C:\\App\\a.exe" ', "wait": True, "waitSeconds": 9999},
            {"type": "download_url", "url": "https://a.com/x.xlsx", "filename": "x.xlsx"},
            {"type": "이상한타입"},
        ]
    )
    assert [s["type"] for s in steps] == [
        "open_url", "focus_window", "screen_click", "screen_click", "type_text",
        "key_press", "wait", "pause", "launch_app", "download_url",
    ]
    assert steps[0]["url"] == "https://naver.com"
    assert steps[1]["window"] == "Chrome" and steps[1]["maximize"] is False
    assert steps[2]["x"] == 120 and steps[2]["button"] == "double"
    assert steps[3]["button"] == "left"
    assert steps[4]["secretRef"] == "kb_pw" and steps[4]["method"] == "type"
    assert steps[6]["ms"] == 2500
    assert steps[7]["timeoutSec"] == 7200
    assert steps[8]["path"] == "C:\\App\\a.exe" and steps[8]["waitSeconds"] == 600


def test_legacy_v2_steps_become_simple_v3_steps():
    steps = normalize_steps(
        [
            {"type": "goto", "url": "https://bank.example"},
            {"type": "wait", "ms": 1000},
            {"type": "wait_for_login", "timeoutMs": 120000},
            {"type": "click", "selector": "#a"},
            {"type": "fill", "selector": "#b", "value": "x"},
            {"type": "browser_bookmark", "title": "카카오 백업"},
            {"type": "browser_bookmark", "url": "https://kakao.example"},
            {"type": "browser_steps", "steps": [{"type": "click", "selector": "#c"}]},
        ]
    )
    assert [s["type"] for s in steps] == [
        "open_url", "wait", "pause", "pause", "pause", "open_url", "pause",
    ]
    # 연속된 옛 브라우저 단계(click·fill)는 안내 한 번으로 합쳐진다.
    assert steps[3]["migrated"] is True
    assert "북마크" in steps[4]["message"]
    assert steps[5]["url"] == "https://kakao.example"


def test_start_url_moves_into_first_step():
    task = normalize_task({"name": "은행", "startUrl": "bank.example"})
    assert task["steps"][0]["type"] == "open_url"
    assert task["steps"][0]["url"] == "https://bank.example"
    assert task["steps"][0]["migrated"] is True

    task = normalize_task({"name": "은행", "startUrl": "bank.example", "steps": [{"type": "open_url", "url": "https://a.com"}]})
    assert len(task["steps"]) == 1


def test_task_defaults_and_clamps():
    task = normalize_task({"name": "  ", "timeoutSeconds": 999999, "schedule": {"type": "hourly"}})
    assert task["name"] == "이름 없는 작업"
    assert task["timeoutSeconds"] == 7200
    assert task["schedule"]["type"] == "manual"
    assert task["enabled"] is True


def test_add_update_delete_and_order(store):
    first = store.add({"name": "첫째"})
    second = store.add({"name": "둘째"})
    assert first["id"].startswith("t")
    assert [t["name"] for t in store.tasks()] == ["첫째", "둘째"]

    updated = store.update(first["id"], {"name": "이름 변경", "schedule": {"type": "daily", "time": "08:10"}})
    assert updated["name"] == "이름 변경"
    assert updated["schedule"]["time"] == "08:10"

    ordered = store.reorder(second["id"], -1)
    assert [t["name"] for t in ordered] == ["둘째", "이름 변경"]

    assert store.delete(first["id"]) is True
    assert store.get(first["id"]) is None


def test_export_hides_secret_values(store):
    store.add(
        {
            "name": "비번",
            "steps": [{"type": "type_text", "text": "plain-text-password", "secretRef": "kb_pw"}],
        }
    )
    payload = store.export_payload()
    exported = payload["tasks"][0]["steps"]
    assert "plain-text-password" not in json.dumps(payload, ensure_ascii=False)
    assert exported[0]["secretRef"] == "kb_pw"
    assert "text" not in exported[0]


def test_export_import_roundtrip(store):
    store.add({"name": "A", "steps": [{"type": "open_url", "url": "https://a.example"}]})
    store.add({"name": "B", "steps": [{"type": "wait", "ms": 1000}]})
    payload = store.export_payload()
    assert payload["version"] == 3
    assert len(payload["tasks"]) == 2
    assert "lastRun" not in payload["tasks"][0]

    other = Store(base=store.base.parent / "other")
    added, skipped = other.import_payload(json.loads(json.dumps(payload)))
    assert len(added) == 2 and skipped == []
    assert [t["name"] for t in other.tasks()] == ["A", "B"]


def test_import_single_task_and_array(store):
    added, _ = store.import_payload({"name": "하나", "startUrl": "https://x.example"})
    assert len(added) == 1
    added, _ = store.import_payload([{"name": "둘"}])
    assert len(added) == 1
    assert len(store.tasks()) == 2


def test_import_rejects_unknown_shape(store):
    with pytest.raises(ValueError):
        store.import_payload({"foo": "bar"})


def test_settings_update_is_bounded(store):
    settings = store.update_settings({"graceMinutes": 9999, "keepRunHistory": 1, "unknown": "x"})
    assert settings["graceMinutes"] == 720
    assert settings["keepRunHistory"] == 20
    assert "unknown" not in settings
    assert settings["autostart"] is False


def test_runs_are_recorded(store):
    store.record_run({"taskId": "t1", "name": "테스트", "status": "success", "ts": "2026-12-10T09:00:00"})
    assert store.recent_runs(10)[0]["name"] == "테스트"


def test_v2_tasks_json_loads(tmp_path):
    base = tmp_path / "legacy"
    base.mkdir()
    (base / "tasks.json").write_text(
        json.dumps(
            {
                "version": 1,
                "tasks": [
                    {
                        "id": "told",
                        "name": "v2 은행",
                        "startUrl": "https://obank.kbstar.com",
                        "mode": "steps",
                        "steps": [
                            {"type": "browser_bookmark", "title": "거래내역"},
                            {"type": "screen_click", "x": 100, "y": 200},
                        ],
                        "schedule": {"type": "weekly", "time": "07:30", "days": [0]},
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    store = Store(base=base)
    task = store.tasks()[0]
    assert task["name"] == "v2 은행"
    assert [s["type"] for s in task["steps"]] == ["open_url", "pause", "screen_click"]
    assert task["schedule"]["type"] == "weekly"


def test_open_url_keeps_browser_profile_and_defaults_to_auto():
    steps = normalize_steps(
        [
            {"type": "open_url", "url": "naver.com"},  # 이전 저장분 — 프로필 없음
            {
                "type": "open_url",
                "url": "https://business.kakao.com",
                "browser": "chrome",
                "profile": "Profile 1",
                "profileName": "노조 계정 (jwh1101@naver.com)",
            },
            {"type": "open_url", "url": "https://a.com", "browser": "firefox", "profile": "x"},
            {"type": "open_url", "url": "https://b.com", "browser": "auto", "profile": "Profile 2"},
        ]
    )
    assert steps[0]["browser"] == "auto" and steps[0]["profile"] == ""
    assert steps[1]["browser"] == "chrome" and steps[1]["profile"] == "Profile 1"
    assert steps[1]["profileName"] == "노조 계정 (jwh1101@naver.com)"
    # 모르는 브라우저 이름은 '자동'으로 되돌리고 프로필은 지운다.
    assert steps[2]["browser"] == "auto" and steps[2]["profile"] == ""
    # 자동이면 프로필을 붙여 두지 않는다.
    assert steps[3]["browser"] == "auto" and steps[3]["profile"] == ""


def test_task_roundtrip_keeps_open_url_profile():
    raw = {
        "name": "프로필 작업",
        "steps": [
            {
                "type": "open_url",
                "url": "https://naver.com",
                "browser": "edge",
                "profile": "Default",
                "profileName": "회사 (me@corp.com)",
            }
        ],
    }
    task = normalize_task(raw)
    step = task["steps"][0]
    assert step["browser"] == "edge"
    assert step["profile"] == "Default"
    assert step["profileName"] == "회사 (me@corp.com)"
