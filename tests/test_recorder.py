"""녹화 — 이벤트 컴파일 규칙과 녹화 컨트롤 단위 테스트."""

from __future__ import annotations

import sys
import time

import pytest

from app.paths import IS_WINDOWS
from app.recorder import (
    MAX_WAIT_MS,
    EventCompiler,
    Recorder,
    is_own_window,
    key_name,
    window_label,
)


class FakeHook:
    """Windows 없이 녹화를 검증하는 가짜 전역 훅."""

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


def compiler(**kwargs) -> EventCompiler:
    """0초에 시작한 컴파일러 — 시간을 직접 넣어 규칙만 본다."""
    item = EventCompiler(**kwargs)
    item.begin(0.0)
    return item


# ------------------------------------------------------------------ 시작 주소
def test_open_url_is_first_step_when_url_given():
    comp = compiler(url="https://bank.example", browser="chrome", profile="Profile 1", profile_name="노조 계정")
    assert comp.steps[0] == {
        "type": "open_url",
        "url": "https://bank.example",
        "browser": "chrome",
        "profile": "Profile 1",
        "profileName": "노조 계정",
        "description": "",
        "enabled": True,
    }


def test_open_url_profile_is_cleared_for_auto_browser():
    comp = compiler(url="https://a.example", browser="auto", profile="Default")
    assert comp.steps[0]["browser"] == "auto"
    assert comp.steps[0]["profile"] == ""


def test_no_url_means_no_first_step():
    comp = compiler()
    assert comp.steps == []


# ------------------------------------------------------------------ 클릭
def test_click_becomes_screen_click_with_window_description():
    comp = compiler()
    assert comp.click(120, 340, "left", "네이버 - Chrome", at=1.0) is True
    assert comp.steps == [
        {
            "type": "screen_click",
            "x": 120,
            "y": 340,
            "button": "left",
            "description": "Chrome에서 (120, 340) 클릭",
            "enabled": True,
        }
    ]


def test_right_click_is_recorded_as_right():
    comp = compiler()
    comp.click(10, 20, "right", "", at=1.0)
    assert comp.steps[0]["button"] == "right"


def test_click_inside_own_window_is_ignored():
    comp = compiler()
    assert comp.click(5, 5, "left", "WonyAutoRunner · 내 크롬 그대로 자동화", at=1.0) is False
    assert comp.steps == []


def test_quick_second_click_merges_into_double():
    comp = compiler()
    comp.click(300, 400, "left", "Chrome", at=1.0)
    comp.click(302, 401, "left", "Chrome", at=1.2)  # 200ms · 2px
    assert len(comp.steps) == 1
    assert comp.steps[0]["button"] == "double"


def test_far_or_slow_second_click_stays_separate():
    comp = compiler()
    comp.click(300, 400, "left", "Chrome", at=1.0)
    comp.click(360, 400, "left", "Chrome", at=1.2)  # 60px 떨어짐
    comp.click(300, 400, "left", "Chrome", at=1.35)  # 150ms 뒤 — 직전 클릭과 또 다름
    assert [step["type"] for step in comp.steps] == ["screen_click", "screen_click", "screen_click"]
    assert comp.steps[0]["button"] == "left"


def test_second_click_after_slow_pause_is_not_merged():
    comp = compiler()
    comp.click(300, 400, "left", "Chrome", at=1.0)
    comp.click(300, 400, "left", "Chrome", at=1.9)  # 900ms
    assert len(comp.steps) == 2
    assert comp.steps[1]["button"] == "left"


# ------------------------------------------------------------------ 글자 입력
def test_continuous_typing_becomes_one_type_text_step():
    comp = compiler()
    for index, char in enumerate("hello"):
        comp.char(char, at=1.0 + index * 0.08)
    assert comp.flush() is None
    assert len(comp.steps) == 1
    assert comp.steps[0]["type"] == "type_text"
    assert comp.steps[0]["text"] == "hello"
    assert comp.steps[0]["method"] == "paste"


def test_korean_typing_stays_verbatim():
    comp = compiler()
    for index, char in enumerate("홍길동"):
        comp.char(char, at=1.0 + index * 0.1)
    comp.finish(at=2.0)
    assert comp.steps[0]["text"] == "홍길동"


def test_click_flushes_pending_text_before_click_step():
    comp = compiler()
    comp.char("a", at=1.0)
    comp.char("b", at=1.1)
    comp.click(50, 60, "left", "Chrome", at=1.3)
    assert [step["type"] for step in comp.steps] == ["type_text", "screen_click"]
    assert comp.steps[0]["text"] == "ab"


def test_snapshot_includes_text_still_being_grouped():
    comp = compiler()
    comp.char("abc", at=1.0)
    assert comp.step_count == 1
    snapshot = comp.snapshot()
    assert snapshot[-1]["type"] == "type_text"
    assert snapshot[-1]["text"] == "abc"
    assert comp.steps == []  # snapshot 은 원본을 바꾸지 않는다


# ------------------------------------------------------------------ 특수키
def test_special_key_becomes_key_press_and_cuts_text_group():
    comp = compiler()
    comp.char("id", at=1.0)
    comp.key("Tab", at=1.2)
    comp.char("pw", at=1.3)
    comp.finish(at=1.5)
    assert [step["type"] for step in comp.steps] == ["type_text", "key_press", "type_text"]
    assert comp.steps[1]["keys"] == "Tab"


def test_ctrl_combination_is_kept_as_is():
    comp = compiler()
    comp.key("Ctrl+C", at=1.0)
    assert comp.steps[0]["keys"] == "Ctrl+C"


def test_f9_finishes_recording_and_is_not_a_step():
    comp = compiler()
    comp.char("abc", at=1.0)
    assert comp.key("F9", at=1.2) == "finished"
    assert comp.finished is True
    assert comp.click(1, 2, "left", "Chrome", at=1.3) is False
    steps = comp.finish(at=1.3)
    assert [step["type"] for step in steps] == ["type_text"]


# ------------------------------------------------------------------ 기다리기
def test_long_pause_becomes_rounded_wait_step():
    comp = compiler(record_waits=True)
    comp.click(1, 1, "left", "Chrome", at=1.0)
    comp.click(2, 2, "left", "Chrome", at=3.3)  # 2300ms
    assert [step["type"] for step in comp.steps] == ["screen_click", "wait", "screen_click"]
    assert comp.steps[1]["ms"] == 2500


def test_short_pause_does_not_add_wait():
    comp = compiler(record_waits=True)
    comp.click(1, 1, "left", "Chrome", at=1.0)
    comp.click(2, 2, "left", "Chrome", at=2.0)  # 1000ms < 1200ms
    assert [step["type"] for step in comp.steps] == ["screen_click", "screen_click"]


def test_wait_is_capped_at_fifteen_seconds():
    comp = compiler(record_waits=True)
    comp.click(1, 1, "left", "Chrome", at=1.0)
    comp.click(2, 2, "left", "Chrome", at=61.0)
    assert comp.steps[1]["type"] == "wait"
    assert comp.steps[1]["ms"] == MAX_WAIT_MS == 15000


def test_wait_before_first_click_uses_recording_start():
    comp = compiler(record_waits=True)
    comp.click(9, 9, "left", "Chrome", at=5.0)  # 시작하고 5초 뒤
    assert comp.steps[0]["type"] == "wait"
    assert comp.steps[0]["ms"] == 5000


def test_record_waits_off_skips_wait_steps():
    comp = compiler(record_waits=False)
    comp.click(1, 1, "left", "Chrome", at=1.0)
    comp.click(2, 2, "left", "Chrome", at=10.0)
    assert [step["type"] for step in comp.steps] == ["screen_click", "screen_click"]


# ------------------------------------------------------------------ 이름 규칙
def test_key_name_mapping():
    assert key_name(0x0D) == "Enter"
    assert key_name(0x1B) == "Escape"
    assert key_name(0x26) == "Up"
    assert key_name(0x70) == "F1"
    assert key_name(0x78) == "F9"
    assert key_name(0x41) == "A"
    assert key_name(0x99) == ""


def test_window_label_and_own_window_detection():
    assert window_label("네이버 - Chrome") == "Chrome"
    assert window_label("카카오톡") == "카카오톡"
    assert window_label("") == ""
    assert is_own_window("WonyAutoRunner · 내 크롬 그대로 자동화") is True
    assert is_own_window("네이버 - Chrome") is False


# ------------------------------------------------------------------ Recorder
def test_recorder_start_stop_collects_steps(fake_backend):
    recorder = Recorder(backend=fake_backend, hook_factory=FakeHook)
    result = recorder.start(url="https://example.com", browser="auto", record_waits=True)
    assert result["ok"] is True
    assert result["session"] == 1
    assert result["active"] is True
    assert ("url", "https://example.com", "auto", "") in fake_backend.calls
    assert ("beep",) in fake_backend.calls
    hook = recorder.hook
    assert hook.started is True

    hook.compiler.click(100, 200, "left", "Chrome")
    hook.compiler.char("hi")
    hook.compiler.key("Enter")
    status = recorder.status()
    assert status["active"] is True
    assert status["stepCount"] >= 1

    stopped = recorder.stop(reason="manual")
    assert hook.stopped is True
    assert stopped["ok"] is True
    assert stopped["session"] == 1
    assert [step["type"] for step in stopped["steps"]] == ["open_url", "screen_click", "type_text", "key_press"]
    assert stopped["active"] is False
    assert stopped["finished"] is True
    assert recorder.status()["steps"] == stopped["steps"]


def test_recorder_refuses_second_start(fake_backend):
    recorder = Recorder(backend=fake_backend, hook_factory=FakeHook)
    assert recorder.start(append=False)["ok"] is True
    again = recorder.start()
    assert again["ok"] is False
    assert "이미 녹화 중" in again["message"]
    recorder.stop()


def test_recorder_stop_when_idle_is_friendly(fake_backend):
    recorder = Recorder(backend=fake_backend, hook_factory=FakeHook)
    result = recorder.stop()
    assert result["ok"] is False
    assert "녹화 중이 아닙니다" in result["message"]


def test_recorder_hook_finish_stops_and_keeps_session(fake_backend):
    """F9 로 끝난 경우 — 별도 스레드에서 정리되고 결과가 남는다."""
    recorder = Recorder(backend=fake_backend, hook_factory=FakeHook)
    recorder.start(url="https://example.com")
    recorder.hook.compiler.click(11, 22, "left", "Chrome")
    recorder._on_hook_finish("F9")
    end = time.time() + 3
    while time.time() < end and recorder.status()["active"]:
        time.sleep(0.02)
    status = recorder.status()
    assert status["active"] is False
    assert status["reason"] == "F9"
    assert [step["type"] for step in status["steps"]] == ["open_url", "screen_click"]


def test_recorder_marks_append_mode(fake_backend):
    recorder = Recorder(backend=fake_backend, hook_factory=FakeHook)
    result = recorder.start(append=True)
    assert result["append"] is True
    assert recorder.status()["append"] is True
    recorder.stop()


@pytest.mark.skipif(IS_WINDOWS, reason="Linux 전용 안내 문구 확인")
def test_recorder_explains_windows_only(fake_backend):
    recorder = Recorder(backend=fake_backend)
    result = recorder.start()
    assert result["ok"] is False
    assert result["supported"] is False
    assert "Windows" in result["message"]


def test_recorder_survives_open_url_failure(fake_backend):
    def boom(*args, **kwargs):
        raise RuntimeError("브라우저를 찾지 못했습니다.")

    fake_backend.open_url = boom
    recorder = Recorder(backend=fake_backend, hook_factory=FakeHook)
    result = recorder.start(url="https://example.com")
    assert result["ok"] is True  # 주소 열기 실패는 녹화를 막지 않는다
    assert "열지 못했습니다" in recorder.status()["message"]
    recorder.stop()


# ------------------------------------------------------------------ 마우스 스크롤
def test_scroll_accumulates_and_creates_step():
    comp = compiler()
    # 휠 아래로 2번 (-120씩 2번 = -240)
    comp.scroll(-120, 100, 200, at=0.5)
    comp.scroll(-120, 105, 202, at=0.8)
    # 1.5초 뒤 다른 클릭 -> 스크롤 flush
    comp.click(300, 400, "left", at=2.0)
    steps = comp.finish()
    types = [s["type"] for s in steps]
    assert types == ["mouse_scroll", "wait", "screen_click"]
    scroll_step = steps[0]
    assert scroll_step["type"] == "mouse_scroll"
    assert scroll_step["delta"] == -240
    assert scroll_step["clicks"] == -2
    assert scroll_step["x"] == 100
    assert scroll_step["y"] == 200


def test_scroll_direction_change_splits_steps():
    comp = compiler()
    # 아래로 (-360)
    comp.scroll(-360, 100, 200, at=0.5)
    # 바로 위로 (+240)
    comp.scroll(240, 100, 200, at=0.7)
    steps = comp.finish()
    types = [s["type"] for s in steps]
    assert types == ["mouse_scroll", "mouse_scroll"]
    assert steps[0]["delta"] == -360
    assert steps[0]["clicks"] == -3
    assert steps[1]["delta"] == 240
    assert steps[1]["clicks"] == 2

