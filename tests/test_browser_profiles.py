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
