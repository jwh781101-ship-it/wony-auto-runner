import time

import pytest

from app.engine import Engine, build_scope, scope_text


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


def key_steps(*keys, off=()):
    steps = []
    for index, key in enumerate(keys, 1):
        step = {"type": "key_press", "keys": key}
        if index in off:
            step["enabled"] = False
        steps.append(step)
    return steps


def pressed_keys(fake_backend):
    return [call[1] for call in fake_backend.calls if call[0] == "keys"]


# ------------------------------------------------------------------ v3.2.0 부분 실행
def test_build_scope_full_from_and_single(store):
    task = store.add({"name": "세 단계", "steps": key_steps("A", "B", "C")})

    scope, problem = build_scope(task)
    assert scope is None and problem == ""  # 지정이 없으면 전체 실행 — 예전과 같다.

    scope, problem = build_scope(task, start_step=2)
    assert problem == ""
    assert scope == {"mode": "range", "start": 2, "end": 3}
    assert scope_text(scope, task) == "2번 단계부터 끝까지"

    scope, problem = build_scope(task, start_step=1, end_step=2)
    assert scope == {"mode": "range", "start": 1, "end": 2}
    assert scope_text(scope, task) == "1~2번 단계"

    scope, problem = build_scope(task, single_step=3)
    assert scope == {"mode": "single", "start": 3, "end": 3}
    assert scope_text(scope, task) == "3번 단계만"

    # 시작과 끝이 같은 범위도 '한 단계만'으로 본다.
    scope, _ = build_scope(task, start_step=2, end_step=2)
    assert scope == {"mode": "single", "start": 2, "end": 2}


def test_build_scope_rejects_impossible_requests(store):
    task = store.add({"name": "세 단계", "steps": key_steps("A", "B", "C", off=(2,))})
    assert "1~3" in build_scope(task, start_step=9)[1]
    assert "1~3" in build_scope(task, single_step=0)[1]
    assert "꺼져" in build_scope(task, single_step=2)[1]
    assert "꺼져" in build_scope(task, start_step=2)[1]
    assert "앞에" in build_scope(task, start_step=3, end_step=1)[1]
    assert "함께" in build_scope(task, start_step=1, single_step=1)[1]
    assert "끝 단계" in build_scope(task, end_step=2)[1]
    empty = store.add({"name": "빈 작업", "steps": []})
    assert "단계가 없습니다" in build_scope(empty)[1]
    assert "단계가 없습니다" in build_scope(empty, start_step=1)[1]


def test_run_from_step_to_end(engine, store, fake_backend):
    task = store.add({"name": "세 단계", "steps": key_steps("A", "B", "C")})
    engine.start()
    scope, problem = build_scope(store.get(task["id"]), start_step=2)
    assert problem == ""
    ok, message = engine.submit_run(task["id"], trigger="manual", scope=scope)
    assert ok, message
    assert wait_done(store, task["id"]) == "success"

    assert pressed_keys(fake_backend) == ["B", "C"]
    record = store.get(task["id"])["lastRun"]
    assert record["scopeText"] == "2번 단계부터 끝까지"
    assert "2번 단계부터 끝까지 2개 단계" in record["message"]
    logs = " ".join(row["m"] for row in record["logs"])
    assert "2번 단계부터 끝까지 실행합니다" in logs
    assert "수동 · 2번 단계부터 끝까지" in logs
    assert store.recent_runs(5)[0]["scopeText"] == "2번 단계부터 끝까지"


def test_run_single_step_only(engine, store, fake_backend):
    task = store.add({"name": "세 단계", "steps": key_steps("A", "B", "C")})
    engine.start()
    scope, _ = build_scope(store.get(task["id"]), single_step=3)
    engine.submit_run(task["id"], scope=scope)
    assert wait_done(store, task["id"]) == "success"

    assert pressed_keys(fake_backend) == ["C"]
    record = store.get(task["id"])["lastRun"]
    assert record["message"] == "3번 단계 하나만 실행했습니다."
    logs = " ".join(row["m"] for row in record["logs"])
    assert "3번 단계 하나만 실행합니다" in logs
    assert "[3/3]" in logs
    assert store.recent_runs(5)[0]["scopeText"] == "3번 단계만"


def test_partial_run_skips_disabled_steps_inside_range(engine, store, fake_backend):
    task = store.add({"name": "네 단계", "steps": key_steps("A", "B", "C", "D", off=(2,))})
    engine.start()
    scope, _ = build_scope(store.get(task["id"]), start_step=1, end_step=3)
    engine.submit_run(task["id"], scope=scope)
    assert wait_done(store, task["id"]) == "success"

    assert pressed_keys(fake_backend) == ["A", "C"]
    logs = " ".join(row["m"] for row in store.get(task["id"])["lastRun"]["logs"])
    assert "끈 단계 1개는 건너뜁니다" in logs
    assert "1~3번 단계 2개를 실행했습니다." in store.get(task["id"])["lastRun"]["message"]


def test_full_run_message_and_scope_stay_as_before(engine, store, fake_backend):
    task = store.add({"name": "세 단계", "steps": key_steps("A", "B", "C")})
    engine.start()
    engine.submit_run(task["id"])
    assert wait_done(store, task["id"]) == "success"
    record = store.get(task["id"])["lastRun"]
    assert record["message"] == "3개 단계를 실행했습니다."
    assert record["scope"] is None and record["scopeText"] == ""
    assert pressed_keys(fake_backend) == ["A", "B", "C"]
    logs = " ".join(row["m"] for row in record["logs"])
    assert "[1/3]" in logs and "[3/3]" in logs


def test_scheduled_run_still_has_no_scope(store, fake_backend):
    from datetime import datetime

    engine = Engine(store, backend=fake_backend)
    now = datetime.now()
    task = store.add(
        {
            "name": "예약",
            "steps": key_steps("A", "B"),
            "schedule": {"type": "daily", "time": f"{now.hour:02d}:{now.minute:02d}"},
        }
    )
    engine._tick()  # noqa: SLF001
    kind, payload = engine.q.get_nowait()
    assert kind == "run"
    assert payload["task_id"] == task["id"]
    assert payload["trigger"] == "schedule"
    assert payload["scope"] is None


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

