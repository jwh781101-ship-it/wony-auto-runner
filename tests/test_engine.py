import time

import pytest

from app.engine import Engine


def wait_until(predicate, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    return predicate()


def wait_done(store, task_id, timeout=8.0):
    return wait_until(lambda: ((store.get(task_id) or {}).get("lastRun") or {}).get("status"), timeout)


def last_status(store, task_id):
    task = store.get(task_id) or {}
    return (task.get("lastRun") or {}).get("status")


def test_runs_all_five_blocks_in_order(engine, store, fake_backend):
    task = store.add(
        {
            "name": "다섯 블록",
            "steps": [
                {"type": "open_url", "url": "https://business.kakao.com"},
                {"type": "focus_window", "window": "Chrome", "maximize": True},
                {"type": "screen_click", "x": 300, "y": 450, "button": "double"},
                {"type": "type_text", "text": "안녕하세요"},
                {"type": "key_press", "keys": "Enter"},
                {"type": "wait", "ms": 50},
            ],
        }
    )
    engine.start()
    ok, message = engine.submit_run(task["id"], trigger="manual")
    assert ok, message
    assert wait_done(store, task["id"]) == "success"

    kinds = [call[0] for call in fake_backend.calls]
    assert kinds == ["url", "focus", "click", "paste", "keys", "beep"] or kinds == [
        "url", "focus", "click", "paste", "keys"
    ]
    assert ("click", 300, 450, "double") in fake_backend.calls
    assert ("paste", "안녕하세요") in fake_backend.calls


def test_secret_value_is_used_but_not_logged(engine, store, fake_backend):
    engine.secrets.set("kb_pw", "super-secret-123")
    task = store.add(
        {
            "name": "비번 입력",
            "steps": [{"type": "type_text", "secretRef": "kb_pw"}],
        }
    )
    engine.start()
    engine.submit_run(task["id"])
    assert wait_done(store, task["id"]) == "success"
    assert ("paste", "super-secret-123") in fake_backend.calls
    logs = " ".join(row["m"] for row in engine.current_logs)
    assert "super-secret-123" not in logs
    assert "super-secret-123" not in str(store.recent_runs(5))


def test_click_without_position_fails_with_friendly_message(engine, store):
    task = store.add({"name": "좌표 없음", "steps": [{"type": "screen_click", "x": 0, "y": 0}]})
    engine.start()
    engine.submit_run(task["id"])
    assert wait_done(store, task["id"]) == "error"
    record = store.get(task["id"])["lastRun"]
    assert "위치" in record["message"]


def test_missing_window_fails(engine, store):
    task = store.add(
        {"name": "없는 창", "steps": [{"type": "focus_window", "window": "없는창"}]}
    )
    engine.start()
    engine.submit_run(task["id"])
    assert wait_done(store, task["id"]) == "error"


def test_pause_waits_for_continue(engine, store):
    task = store.add(
        {
            "name": "일시정지",
            "steps": [
                {"type": "pause", "message": "로그인하고 계속", "timeoutSec": 30},
                {"type": "wait", "ms": 30},
            ],
        }
    )
    engine.start()
    engine.submit_run(task["id"])
    assert wait_until(lambda: engine.pause_state.get("active"))
    assert engine.pause_state["message"] == "로그인하고 계속"
    assert engine.continue_pause() is True
    assert wait_done(store, task["id"]) == "success"


def test_pause_timeout_is_error(engine, store):
    task = store.add(
        {
            "name": "일시정지 시간초과",
            "steps": [{"type": "pause", "message": "기다림", "timeoutSec": 10}],
        }
    )
    # 테스트를 빠르게 하려고 대기 시간을 직접 줄인다(정규화 하한은 10초).
    task = store.get(task["id"])
    task["steps"][0]["timeoutSec"] = 1
    store._tasks[0] = task  # noqa: SLF001 - 테스트 편의
    engine.start()
    engine.submit_run(task["id"])
    assert wait_until(lambda: engine.pause_state.get("active"))
    assert wait_done(store, task["id"], timeout=6) == "error"


def test_stop_during_wait(engine, store):
    task = store.add({"name": "긴 대기", "steps": [{"type": "wait", "ms": 10000}]})
    engine.start()
    engine.submit_run(task["id"])
    assert wait_until(lambda: engine.current is not None)
    assert engine.stop_current() is True
    assert wait_done(store, task["id"]) == "stopped"


def test_scheduler_queues_due_task(store, fake_backend):
    from datetime import datetime

    engine = Engine(store, backend=fake_backend)
    now = datetime.now()
    task = store.add(
        {
            "name": "예약",
            "steps": [{"type": "wait", "ms": 10}],
            "schedule": {"type": "daily", "time": f"{now.hour:02d}:{now.minute:02d}"},
        }
    )
    engine._tick()  # noqa: SLF001
    assert task["id"] in engine.pending
    assert engine.q.qsize() == 1


def test_disabled_task_is_not_scheduled(store, fake_backend):
    from datetime import datetime

    engine = Engine(store, backend=fake_backend)
    now = datetime.now()
    store.add(
        {
            "name": "꺼진 예약",
            "enabled": False,
            "steps": [{"type": "wait", "ms": 10}],
            "schedule": {"type": "daily", "time": f"{now.hour:02d}:{now.minute:02d}"},
        }
    )
    engine._tick()  # noqa: SLF001
    assert not engine.pending


def test_type_text_with_empty_value_fails(engine, store):
    task = store.add({"name": "빈 글자", "steps": [{"type": "type_text", "text": ""}]})
    engine.start()
    engine.submit_run(task["id"])
    assert wait_done(store, task["id"]) == "error"
    record = store.get(task["id"])["lastRun"]
    assert "글자" in record["message"]


def test_no_steps_is_error(engine, store):
    task = store.add({"name": "빈 작업", "steps": []})
    engine.start()
    engine.submit_run(task["id"])
    assert wait_done(store, task["id"]) == "error"


def test_duplicate_submit_is_rejected(engine, store):
    task = store.add({"name": "중복", "steps": [{"type": "wait", "ms": 200}]})
    engine.submit_run(task["id"])
    ok, message = engine.submit_run(task["id"])
    assert ok is False
    assert "대기" in message or "실행" in message


def test_download_path_helpers(engine, tmp_path):
    folder = tmp_path / "out"
    folder.mkdir()
    target = engine._unique_download_path(folder, "거래내역.xlsx")  # noqa: SLF001
    assert target.suffix == ".xlsx"
    target.write_bytes(b"x")
    second = engine._unique_download_path(folder, "거래내역.xlsx")  # noqa: SLF001
    assert second.name != target.name
    assert "_2" in second.stem


def test_open_url_passes_selected_browser_and_profile(engine, store, fake_backend):
    task = store.add(
        {
            "name": "프로필 크롬",
            "steps": [
                {
                    "type": "open_url",
                    "url": "https://naver.com",
                    "browser": "chrome",
                    "profile": "Profile 1",
                    "profileName": "노조 계정",
                }
            ],
        }
    )
    engine.start()
    engine.submit_run(task["id"])
    assert wait_done(store, task["id"]) == "success"
    assert ("url", "https://naver.com", "chrome", "Profile 1") in fake_backend.calls
    logs = " ".join(row["m"] for row in engine.current_logs)
    assert "노조 계정" in logs


def test_open_url_auto_is_the_default(engine, store, fake_backend):
    task = store.add({"name": "기본 브라우저", "steps": [{"type": "open_url", "url": "https://a.com"}]})
    engine.start()
    engine.submit_run(task["id"])
    assert wait_done(store, task["id"]) == "success"
    assert ("url", "https://a.com", "auto", "") in fake_backend.calls


def test_mouse_scroll_step(engine, store, fake_backend):
    task = store.add(
        {
            "name": "스크롤 테스트",
            "steps": [
                {"type": "mouse_scroll", "clicks": -5, "x": 500, "y": 600},
                {"type": "mouse_scroll", "delta": 360, "x": 0, "y": 0},
            ],
        }
    )
    engine.start()
    engine.submit_run(task["id"])
    assert wait_done(store, task["id"]) == "success"
    assert ("scroll", -600, 500, 600) in fake_backend.calls
    assert ("scroll", 360, 0, 0) in fake_backend.calls

