"""크롬·엣지 프로필 읽기 · 프로필별 주소 열기 테스트.

Windows 가 없어도 검증할 수 있도록 경로 계산은 `env` 로, 실행은 가짜 실행 파일로
바꿔 끼울 수 있게 만들어 두었다.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app import chrome


LOCAL_STATE = {
    "os_crypt": {"encrypted_key": "x"},
    "profile": {
        "info_cache": {
            "Default": {
                "name": "개인",
                "user_name": "jwh781101@gmail.com",
                "gaia_name": "정원희",
            },
            "Profile 1": {"name": "노조 계정", "user_name": "jwh1101@naver.com"},
            "Profile 2": {"name": "업무"},  # 이메일 없는 프로필
        },
        "last_used": "Profile 1",
    },
}


def make_user_data(tmp_path: Path, browser: str = "chrome", state: dict | None = LOCAL_STATE) -> Path:
    """%LOCALAPPDATA% 아래에 브라우저 User Data 폴더를 만든다."""
    local = tmp_path / "Local"
    base = local.joinpath(*chrome.BROWSERS[browser]["user_data"])
    base.mkdir(parents=True, exist_ok=True)
    for directory in (state or {}).get("profile", {}).get("info_cache", {}):
        (base / directory).mkdir(exist_ok=True)
    if state is not None:
        (base / "Local State").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    return local


def test_parse_profiles_reads_name_email_and_label():
    items = chrome.parse_profiles(LOCAL_STATE, "chrome")
    assert [item["dir"] for item in items] == ["Default", "Profile 1", "Profile 2"]
    personal = items[0]
    assert personal["name"] == "개인"
    assert personal["email"] == "jwh781101@gmail.com"
    assert personal["label"] == "개인 (jwh781101@gmail.com)"
    assert personal["value"] == "chrome|Default"
    assert items[2]["label"] == "업무"


def test_parse_profiles_skips_missing_folders(tmp_path):
    local = make_user_data(tmp_path)
    base = local.joinpath(*chrome.BROWSERS["chrome"]["user_data"])
    (base / "Profile 2").rmdir()  # 지운 프로필 폴더
    items = chrome.parse_profiles(LOCAL_STATE, "chrome", base)
    assert [item["dir"] for item in items] == ["Default", "Profile 1"]


def test_parse_profiles_handles_empty_or_broken_state():
    assert chrome.parse_profiles(None) == []
    assert chrome.parse_profiles({}) == []
    assert chrome.parse_profiles({"profile": {"info_cache": []}}) == []


def test_read_local_state_broken_file_returns_none(tmp_path):
    path = tmp_path / "Local State"
    path.write_text("{not json", encoding="utf-8")
    assert chrome.read_local_state(path) is None
    assert chrome.read_local_state(tmp_path / "없는파일") is None


def test_list_profiles_reads_chrome_and_reports_sources(tmp_path):
    local = make_user_data(tmp_path, "chrome")
    payload = chrome.list_profiles(env={"LOCALAPPDATA": str(local)})
    assert payload["ok"] is True
    assert len(payload["profiles"]) == 3
    sources = {item["browser"]: item for item in payload["sources"]}
    assert sources["chrome"]["found"] is True
    assert sources["chrome"]["count"] == 3
    assert sources["edge"]["found"] is False
    assert "프로필 3개" in payload["message"]


def test_list_profiles_returns_empty_outside_windows(tmp_path):
    payload = chrome.list_profiles(env={})
    assert payload["profiles"] == []
    assert payload["ok"] is True
    assert "Windows" in payload["message"]


def test_list_profiles_reads_edge_same_structure(tmp_path):
    local = make_user_data(tmp_path, "edge")
    payload = chrome.list_profiles(browsers=("edge",), env={"LOCALAPPDATA": str(local)})
    assert [item["dir"] for item in payload["profiles"]] == ["Default", "Profile 1", "Profile 2"]
    assert payload["profiles"][0]["browser"] == "edge"
    assert payload["profiles"][0]["value"] == "edge|Default"


def test_find_browser_exe_uses_install_folders(tmp_path, monkeypatch):
    # 실제 PC 에 설치된 브라우저(레지스트리)가 끼어들지 않게 막는다.
    monkeypatch.setattr(chrome, "_registry_path", lambda browser: None)
    env = {
        "ProgramFiles": str(tmp_path / "PF"),
        "ProgramFiles(x86)": str(tmp_path / "PF86"),
        "LOCALAPPDATA": str(tmp_path / "Local"),
    }
    target = Path(env["ProgramFiles(x86)"]) / "Google" / "Chrome" / "Application" / "chrome.exe"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"MZ")
    assert chrome.find_browser_exe("chrome", env) == str(target)
    assert chrome.find_browser_exe("edge", env) is None


def test_exe_candidates_order():
    env = {
        "ProgramFiles": r"C:\Program Files",
        "ProgramFiles(x86)": r"C:\Program Files (x86)",
        "LOCALAPPDATA": r"C:\Users\me\AppData\Local",
    }
    candidates = chrome.exe_candidates("chrome", env)
    assert len(candidates) == 3
    assert Path(candidates[0]) == Path(env["ProgramFiles"]) / "Google/Chrome/Application/chrome.exe"
    assert Path(candidates[1]) == Path(env["ProgramFiles(x86)"]) / "Google/Chrome/Application/chrome.exe"
    assert "Local" in candidates[2]


def test_build_argv_adds_profile_directory():
    argv = chrome.build_argv(r"C:\Chrome\chrome.exe", "https://naver.com", "Profile 1")
    assert argv == [
        r"C:\Chrome\chrome.exe",
        "--profile-directory=Profile 1",
        "https://naver.com",
    ]
    assert chrome.build_argv("chrome.exe", "https://naver.com") == ["chrome.exe", "https://naver.com"]


def test_open_url_launches_selected_profile(tmp_path, monkeypatch):
    local = make_user_data(tmp_path, "chrome")
    monkeypatch.setattr(chrome, "_registry_path", lambda browser: None)
    env = {"LOCALAPPDATA": str(local)}
    exe = local / "Google" / "Chrome" / "Application" / "chrome.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ")
    launched: list[list[str]] = []

    class FakeProcess:
        pid = 4242

    def fake_popen(argv, **kwargs):
        launched.append(list(argv))
        return FakeProcess()

    monkeypatch.setattr(chrome.subprocess, "Popen", fake_popen)
    result = chrome.open_url(
        "https://naver.com",
        "chrome",
        "Profile 1",
        profile_name="노조 계정 (jwh1101@naver.com)",
        env=env,
    )
    assert result["ok"] is True
    assert result["browser"] == "chrome"
    assert launched == [[str(exe), "--profile-directory=Profile 1", "https://naver.com"]]
    assert "노조 계정" in result["message"]


def test_open_url_rejects_unknown_profile(tmp_path, monkeypatch):
    local = make_user_data(tmp_path, "chrome")
    monkeypatch.setattr(chrome, "_registry_path", lambda browser: None)
    env = {"LOCALAPPDATA": str(local)}
    exe = local / "Google" / "Chrome" / "Application" / "chrome.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ")
    monkeypatch.setattr(chrome.subprocess, "Popen", lambda *a, **k: pytest.fail("실행되면 안 된다"))
    with pytest.raises(RuntimeError, match="프로필이 없습니다"):
        chrome.open_url("https://naver.com", "chrome", "Profile 9", env=env)


def test_open_url_without_browser_is_friendly(tmp_path, monkeypatch):
    # 이 PC 에 크롬이 설치되어 있어도 실행하지 않도록 실행 파일 탐색을 비운다.
    monkeypatch.setattr(chrome, "find_browser_exe", lambda browser, env=None: None)
    with pytest.raises(RuntimeError, match="설치"):
        chrome.open_url("https://naver.com", "chrome", "Default", env={"LOCALAPPDATA": str(tmp_path)})


# --------------------------------------------------- 주소를 연 창 앞으로 가져오기

def win(hwnd: int, title: str, process: str = "chrome.exe", z: int = 0, foreground: bool = False,
        minimized: bool = False) -> dict:
    return {
        "hwnd": hwnd,
        "title": title,
        "process": process,
        "z": z,
        "foreground": foreground,
        "minimized": minimized,
        "maximized": False,
    }


def test_pick_browser_window_prefers_newly_opened_window():
    before = [win(1, "은행 - Chrome", foreground=True, z=0), win(2, "개인 - Chrome", z=1)]
    after = [
        win(3, "노조 - Chrome", foreground=True, z=0),  # 새로 뜬 프로필 창
        win(2, "개인 - Chrome", z=1),
        win(1, "은행 - Chrome", z=2),
    ]
    picked = chrome.pick_browser_window(before, after, "chrome.exe", "https://naver.com")
    assert picked is not None and picked["hwnd"] == 3


def test_pick_browser_window_prefers_window_that_came_forward():
    # 이미 켜 둔 프로필 창에 새 탭으로 열린 경우 — 새 창은 없고 앞 창이 바뀐다.
    before = [win(1, "개인 - Chrome", foreground=True, z=0), win(2, "노조 - Chrome", z=1)]
    after = [win(2, "노조 - Chrome", foreground=True, z=0), win(1, "개인 - Chrome", z=1)]
    picked = chrome.pick_browser_window(before, after, "chrome.exe", "https://naver.com")
    assert picked is not None and picked["hwnd"] == 2


def test_pick_browser_window_uses_title_match_when_nothing_moved():
    before = [win(1, "네이버 - Chrome", foreground=True, z=0), win(2, "작업 목록 - Chrome", z=1)]
    after = [
        win(2, "jwh781101/wony-auto-runner: 자동화", z=0),
        win(1, "네이버 - Chrome", foreground=True, z=1),
    ]
    picked = chrome.pick_browser_window(
        before, after, "chrome.exe", "https://github.com/jwh781101/wony-auto-runner"
    )
    assert picked is not None and picked["hwnd"] == 2


def test_pick_browser_window_keeps_minimized_window_as_candidate():
    before = [win(1, "메모장", process="notepad.exe", foreground=True)]
    after = [
        win(1, "메모장", process="notepad.exe", foreground=True, z=0),
        win(7, "은행 - Chrome", minimized=True, z=3),
    ]
    picked = chrome.pick_browser_window(before, after, "chrome.exe", "https://bank.example")
    assert picked is not None and picked["hwnd"] == 7
    assert picked["minimized"] is True


def test_pick_browser_window_auto_accepts_other_browsers_only():
    after = [win(1, "메모장", process="notepad.exe", foreground=True)]
    assert chrome.pick_browser_window([], after, "", "https://naver.com") is None
    after.append(win(2, "Whale - 네이버", process="whale.exe", foreground=True, z=0))
    assert chrome.pick_browser_window([], after, "", "https://naver.com")["hwnd"] == 2


def test_pick_browser_window_respects_wanted_process():
    after = [win(2, "은행 - Edge", process="msedge.exe", foreground=True)]
    assert chrome.pick_browser_window([], after, "chrome.exe", "https://bank.example") is None
    assert chrome.pick_browser_window([], after, "msedge.exe", "https://bank.example")["hwnd"] == 2


def test_pick_browser_window_handles_sparse_entries():
    after = [
        {"hwnd": 0, "title": "제목 없는 창"},
        {"hwnd": 5, "title": ""},
        {"hwnd": 6, "title": "은행 - Chrome", "process": "chrome.exe"},  # z·foreground 없음
    ]
    picked = chrome.pick_browser_window(None, after, "chrome.exe", "https://bank.example")
    assert picked is not None and picked["hwnd"] == 6
    assert chrome.pick_browser_window(None, [], "chrome.exe", "x") is None


def test_focus_after_open_waits_then_activates_new_window():
    before = [win(1, "기존 - Chrome", foreground=True)]
    without_new = [win(1, "기존 - Chrome", foreground=True)]
    with_new = [win(9, "새 탭 - Chrome", z=0), win(1, "기존 - Chrome", foreground=True, z=1)]
    frames = [without_new, with_new]
    sleeps: list[float] = []
    activated: list[int] = []

    def snapshot():
        return frames.pop(0) if frames else with_new

    def activate(hwnd, _item):
        activated.append(hwnd)
        return True

    result = chrome.focus_after_open(
        "chrome.exe", "https://naver.com", before, snapshot, activate, sleep=sleeps.append
    )
    assert result["ok"] is True
    assert result["hwnd"] == 9
    assert activated == [9]
    assert sleeps[0] == pytest.approx(chrome.FOCUS_SETTLE)
    assert len(sleeps) == 2  # 대기 한 번 + 창이 아직 안 떠서 다시 본 한 번


def test_focus_after_open_skips_activation_when_already_foreground():
    before = [win(1, "다른 창", process="notepad.exe", foreground=True)]
    after = [win(9, "새 탭 - Chrome", foreground=True, z=0)]
    activated: list[int] = []

    result = chrome.focus_after_open(
        "chrome.exe", "https://naver.com", before,
        lambda: after, lambda hwnd, _item: activated.append(hwnd) or True, sleep=lambda _s: None,
    )
    assert result["ok"] is True
    assert activated == []  # 이미 앞에 있으면 건드리지 않는다


def test_focus_after_open_retries_activation_before_giving_up():
    before: list[dict] = []
    after = [win(9, "새 탭 - Chrome", z=0)]
    answers = [False, True]

    def activate(_hwnd, _item):
        return answers.pop(0) if answers else False

    result = chrome.focus_after_open(
        "chrome.exe", "https://naver.com", before, lambda: after, activate, sleep=lambda _s: None
    )
    assert result["ok"] is True
    assert result["attempt"] == 2


def test_focus_after_open_reports_failure_without_raising():
    after = [win(9, "새 탭 - Chrome", z=0)]
    blocked = chrome.focus_after_open(
        "chrome.exe", "https://naver.com", [],
        lambda: after, lambda _hwnd, _item: False, sleep=lambda _s: None,
    )
    assert blocked["ok"] is False
    assert "앞으로 가져오지 못했습니다" in blocked["message"]

    def explode():
        raise OSError("창 목록을 읽지 못했습니다")

    missing = chrome.focus_after_open(
        "chrome.exe", "https://naver.com", [], explode, lambda *a: True, sleep=lambda _s: None
    )
    assert missing["ok"] is False
    assert "찾지 못했습니다" in missing["message"]


def test_focus_after_open_stops_after_attempts():
    calls: list[int] = []

    def snapshot():
        calls.append(1)
        return []

    result = chrome.focus_after_open(
        "chrome.exe", "https://naver.com", [], snapshot, lambda *a: True,
        attempts=3, interval=0, sleep=lambda _s: None,
    )
    assert result["ok"] is False
    assert len(calls) == 3


def _prepare_fake_chrome(tmp_path, monkeypatch):
    local = make_user_data(tmp_path, "chrome")
    monkeypatch.setattr(chrome, "_registry_path", lambda browser: None)
    env = {"LOCALAPPDATA": str(local)}
    exe = local / "Google" / "Chrome" / "Application" / "chrome.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ")
    launched: list[list[str]] = []

    class FakeProcess:
        pid = 4242

    def fake_popen(argv, **kwargs):
        launched.append(list(argv))
        return FakeProcess()

    monkeypatch.setattr(chrome.subprocess, "Popen", fake_popen)
    return env, exe, launched


def test_open_url_focuses_opened_window(tmp_path, monkeypatch):
    env, exe, launched = _prepare_fake_chrome(tmp_path, monkeypatch)
    asked: list[tuple[str, str]] = []

    def focus(process, url):
        asked.append((process, url))
        return {"ok": True, "hwnd": 9, "title": "새 탭 - Chrome", "message": "앞으로 가져왔습니다."}

    result = chrome.open_url(
        "https://naver.com", "chrome", "Profile 1", env=env, focus=focus
    )
    assert launched == [[str(exe), "--profile-directory=Profile 1", "https://naver.com"]]
    assert asked == [("chrome.exe", "https://naver.com")]
    assert result["ok"] is True
    assert result["focus"]["hwnd"] == 9
    assert "앞으로 가져왔습니다" in result["message"]


def test_open_url_stays_successful_when_focus_fails(tmp_path, monkeypatch):
    env, _exe, _launched = _prepare_fake_chrome(tmp_path, monkeypatch)

    def broken_focus(_process, _url):
        raise RuntimeError("포커스 실패")

    result = chrome.open_url("https://naver.com", "chrome", env=env, focus=broken_focus)
    assert result["ok"] is True
    assert result["focus"]["ok"] is False
    assert "앞으로 가져오지 못했습니다" in result["message"]


def test_open_url_without_focus_keeps_old_result(tmp_path, monkeypatch):
    env, _exe, _launched = _prepare_fake_chrome(tmp_path, monkeypatch)
    result = chrome.open_url("https://naver.com", "chrome", env=env)
    assert result["ok"] is True
    assert result["focus"] is None
    assert result["message"] == "Chrome 기본 프로필에 새 탭으로 열었습니다."
