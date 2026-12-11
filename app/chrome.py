"""크롬·엣지 프로필 읽기와, 고른 프로필로 주소 열기.

`🌐 주소 열기` 단계에서 "노조 계정 크롬 / 개인 크롬"처럼 로그인 계정을 골라
열 수 있도록, Windows PC 의 `Local State` 파일에서 프로필 목록을 읽는다.

    %LOCALAPPDATA%\\Google\\Chrome\\User Data\\Local State
    %LOCALAPPDATA%\\Microsoft\\Edge\\User Data\\Local State

`Local State` 는 JSON 이고 `profile.info_cache` 안에 프로필 폴더 이름
(`Default`, `Profile 1`, …) → {`name`, `user_name`(이메일), …} 가 들어 있다.
파일이 없거나 읽지 못하면(다른 OS 포함) 빈 목록을 돌려주고, 화면에는 이유를
알려 주는 문장을 함께 보낸다.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

#: 지원하는 브라우저 — Local State 위치·실행 파일·프로필 옵션 이름.
BROWSERS: dict[str, dict[str, Any]] = {
    "chrome": {
        "label": "Chrome",
        "process": "chrome.exe",
        "user_data": ("Google", "Chrome", "User Data"),
        "exe": (
            ("ProgramFiles", ("Google", "Chrome", "Application", "chrome.exe")),
            ("ProgramFiles(x86)", ("Google", "Chrome", "Application", "chrome.exe")),
            ("LOCALAPPDATA", ("Google", "Chrome", "Application", "chrome.exe")),
        ),
    },
    "edge": {
        "label": "Edge",
        "process": "msedge.exe",
        "user_data": ("Microsoft", "Edge", "User Data"),
        "exe": (
            ("ProgramFiles(x86)", ("Microsoft", "Edge", "Application", "msedge.exe")),
            ("ProgramFiles", ("Microsoft", "Edge", "Application", "msedge.exe")),
            ("LOCALAPPDATA", ("Microsoft", "Edge", "Application", "msedge.exe")),
        ),
    },
}

DEFAULT_BROWSERS = ("chrome", "edge")


def _env(env: dict[str, str] | None = None) -> dict[str, str]:
    return dict(os.environ if env is None else env)


def browser_spec(browser: str) -> dict[str, Any] | None:
    return BROWSERS.get(str(browser or "").strip().lower())


def user_data_dir(browser: str, env: dict[str, str] | None = None) -> Path | None:
    """`…\\User Data` 폴더. LOCALAPPDATA 가 없으면(주로 Windows 밖) None."""
    spec = browser_spec(browser)
    if not spec:
        return None
    base = _env(env).get("LOCALAPPDATA")
    if not base:
        return None
    return Path(base).joinpath(*spec["user_data"])


def local_state_path(browser: str, env: dict[str, str] | None = None) -> Path | None:
    folder = user_data_dir(browser, env)
    return folder / "Local State" if folder else None


def read_local_state(path: str | Path | None) -> dict[str, Any] | None:
    """Local State JSON 을 읽는다. 없거나 깨졌으면 None."""
    if not path:
        return None
    try:
        with Path(path).open("r", encoding="utf-8", errors="replace") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _profile_sort_key(item: dict[str, Any]) -> tuple[int, int, str]:
    directory = str(item.get("dir") or "")
    if directory.lower() == "default":
        return (0, 0, directory.lower())
    if directory.lower().startswith("profile "):
        suffix = directory.split(" ", 1)[1].strip()
        return (1, int(suffix) if suffix.isdigit() else 999, directory.lower())
    return (2, 0, directory.lower())


def parse_profiles(
    state: dict[str, Any] | None,
    browser: str = "chrome",
    user_data: Path | None = None,
) -> list[dict[str, Any]]:
    """`Local State` 내용에서 프로필 목록을 뽑는다.

    화면에 그대로 쓸 수 있게 `label`("개인 (jwh781101@gmail.com)")을 함께 만든다.
    `user_data` 를 주면 실제로 폴더가 남아 있는 프로필만 남긴다(지운 프로필 제외).
    """
    spec = browser_spec(browser) or {}
    label = str(spec.get("label") or browser)
    profile = (state or {}).get("profile")
    info = profile.get("info_cache") if isinstance(profile, dict) else None
    if not isinstance(info, dict):
        return []

    items: list[dict[str, Any]] = []
    folder_exists = bool(user_data and Path(user_data).is_dir())
    for raw_dir, raw in info.items():
        directory = str(raw_dir or "").strip()
        if not directory:
            continue
        if folder_exists and not (Path(user_data) / directory).exists():  # type: ignore[arg-type]
            continue
        info_item = raw if isinstance(raw, dict) else {}
        name = str(info_item.get("name") or "").strip()
        email = str(
            info_item.get("user_name")
            or info_item.get("gaia_name")
            or info_item.get("account_name")
            or ""
        ).strip()
        if not name:
            name = "기본 프로필" if directory.lower() == "default" else directory
        if email and email.lower() != name.lower():
            pretty = f"{name} ({email})"
        else:
            pretty = name
        items.append(
            {
                "browser": browser,
                "browserLabel": label,
                "dir": directory,
                "name": name,
                "email": email,
                "label": pretty,
                "value": f"{browser}|{directory}",
            }
        )
    items.sort(key=_profile_sort_key)
    return items


def profile_dirs(browser: str, env: dict[str, str] | None = None) -> list[str]:
    """이 PC 에 실제로 있는 프로필 폴더 이름 목록(읽지 못하면 빈 목록)."""
    state = read_local_state(local_state_path(browser, env))
    return [item["dir"] for item in parse_profiles(state, browser, user_data_dir(browser, env))]


def list_profiles(
    browsers: tuple[str, ...] = DEFAULT_BROWSERS,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """/api/chrome-profiles 응답 — 프로필 목록 + 어디서 읽었는지 + 안내 문장."""
    profiles: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []
    for browser in browsers:
        spec = browser_spec(browser)
        if not spec:
            continue
        path = local_state_path(browser, env)
        state = read_local_state(path)
        count = 0
        if state is not None:
            items = parse_profiles(state, browser, user_data_dir(browser, env))
            profiles.extend(items)
            count = len(items)
        sources.append(
            {
                "browser": browser,
                "label": spec["label"],
                "found": state is not None,
                "path": str(path) if path else "",
                "count": count,
            }
        )

    executables = {browser: find_browser_exe(browser, env) or "" for browser in browsers}
    if profiles:
        message = f"브라우저 프로필 {len(profiles)}개를 찾았습니다."
    elif any(source["found"] for source in sources):
        message = "브라우저 설정 파일은 찾았지만 등록된 프로필이 없습니다."
    elif not _env(env).get("LOCALAPPDATA"):
        message = "브라우저 프로필은 Windows PC에서만 읽을 수 있습니다."
    else:
        message = "Chrome·Edge 프로필을 찾지 못했습니다. 브라우저가 설치되어 있는지 확인해 주세요."
    return {
        "ok": True,
        "profiles": profiles,
        "sources": sources,
        "executables": executables,
        "platform": sys.platform,
        "message": message,
    }


def exe_candidates(browser: str, env: dict[str, str] | None = None) -> list[str]:
    """설치 위치 후보 — Program Files, Program Files (x86), LOCALAPPDATA 순."""
    spec = browser_spec(browser)
    if not spec:
        return []
    values = _env(env)
    found: list[str] = []
    for variable, parts in spec["exe"]:
        base = values.get(variable)
        if not base:
            continue
        candidate = str(Path(base).joinpath(*parts))
        if candidate not in found:
            found.append(candidate)
    return found


def _registry_path(browser: str) -> str | None:
    """레지스트리 `App Paths` 에 등록된 실행 파일 경로(Windows 전용)."""
    if not sys.platform.startswith("win"):
        return None
    spec = browser_spec(browser)
    if not spec:
        return None
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:  # pragma: no cover - Windows 밖
        return None
    key = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{spec['process']}"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, key) as handle:
                value, _kind = winreg.QueryValueEx(handle, "")
                text = str(value or "").strip().strip('"')
                if text:
                    return text
        except OSError:
            continue
    return None


def find_browser_exe(browser: str, env: dict[str, str] | None = None) -> str | None:
    for candidate in exe_candidates(browser, env):
        if Path(candidate).is_file():
            return candidate
    registered = _registry_path(browser)
    if registered and Path(registered).is_file():
        return registered
    return None


def build_argv(exe: str, url: str, profile: str = "") -> list[str]:
    """`chrome.exe --profile-directory="Profile 1" <url>` 형태의 인자 목록."""
    argv = [str(exe)]
    directory = str(profile or "").strip()
    if directory:
        argv.append(f"--profile-directory={directory}")
    argv.append(str(url))
    return argv


def open_url(
    url: str,
    browser: str,
    profile: str = "",
    profile_name: str = "",
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """고른 브라우저·프로필로 주소를 연다.

    창이 닫혀 있으면 그 프로필 창을 새로 띄우고, 이미 켜져 있으면 그 프로필 창에
    새 탭으로 열린다(크롬 자체 동작).
    """
    spec = browser_spec(browser)
    if not spec:
        raise RuntimeError(f"모르는 브라우저입니다: {browser}")
    executable = find_browser_exe(browser, env)
    if not executable:
        raise RuntimeError(
            f"{spec['label']}를 찾지 못했습니다. 이 PC에 {spec['label']}가 설치되어 있는지 확인해 주세요."
        )
    directory = str(profile or "").strip()
    if directory:
        known = profile_dirs(browser, env)
        if known and directory not in known:
            raise RuntimeError(
                f"이 PC의 {spec['label']}에 '{directory}' 프로필이 없습니다. "
                "단계에서 '어디서 열기'의 프로필을 다시 골라 주세요."
            )
    subprocess.Popen(build_argv(executable, url, directory), close_fds=True)
    if directory:
        where = f"{spec['label']} '{profile_name or directory}' 프로필"
    else:
        where = f"{spec['label']} 기본 프로필"
    return {
        "ok": True,
        "browser": browser,
        "profile": directory,
        "exe": executable,
        "message": f"{where}에 새 탭으로 열었습니다.",
    }
