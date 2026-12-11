"""크롬·엣지 프로필 읽기와, 고른 프로필로 주소 열기.

`🌐 주소 열기` 단계에서 "노조 계정 크롬 / 개인 크롬"처럼 로그인 계정을 골라
열 수 있도록, Windows PC 의 `Local State` 파일에서 프로필 목록을 읽는다.

    %LOCALAPPDATA%\\Google\\Chrome\\User Data\\Local State
    %LOCALAPPDATA%\\Microsoft\\Edge\\User Data\\Local State

`Local State` 는 JSON 이고 `profile.info_cache` 안에 프로필 폴더 이름
(`Default`, `Profile 1`, …) → {`name`, `user_name`(이메일), …} 가 들어 있다.
파일이 없거나 읽지 못하면(다른 OS 포함) 빈 목록을 돌려주고, 화면에는 이유를
알려 주는 문장을 함께 보낸다.

주소를 연 뒤에는 그 브라우저 창을 앞으로 가져온다(`focus_after_open`).
프로필 창이 여러 개 떠 있어도 방금 열린 창을 골라 내도록, 열기 전후 창 목록을
비교해 "새로 생긴 창 → 앞으로 올라온 창 → 화면 맨 앞 창 → 제목이 주소와 맞는 창"
순으로 고른다. 창 목록을 읽고 활성화하는 일만 `osauto` 에 맡기고, 고르는 규칙은
여기서 순수 함수로 두어 Windows 없이도 테스트한다.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlparse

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

#: 주소를 연 뒤 앞으로 가져올 대상으로 보는 프로세스 이름 — `auto`(기본 브라우저)일 때 쓴다.
BROWSER_PROCESSES: tuple[str, ...] = (
    "chrome.exe",
    "msedge.exe",
    "whale.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "vivaldi.exe",
)

#: 주소를 연 브라우저 창을 앞으로 가져올 때의 기본값.
FOCUS_SETTLE = 0.5  # 창이 실제로 뜰 때까지 기다리는 시간(초)
FOCUS_ATTEMPTS = 8  # 창 목록을 다시 확인하는 횟수
FOCUS_INTERVAL = 0.25  # 다시 확인하는 사이 간격(초)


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


def _title_keywords(url: str) -> list[str]:
    """창 제목에서 찾아볼 단서 — 호스트(`naver.com`)와 주소의 마지막 경로 조각."""
    try:
        parsed = urlparse(str(url or ""))
    except ValueError:
        return []
    keywords: list[str] = []
    host = (parsed.hostname or "").strip().lower()
    if host:
        keywords.append(host)
        bare = host[4:] if host.startswith("www.") else host
        if bare and bare != host:
            keywords.append(bare)
    for part in reversed([piece for piece in parsed.path.split("/") if piece]):
        piece = unquote(part).strip().lower()
        if len(piece) >= 3:
            keywords.append(piece)
            break
    return keywords


def pick_browser_window(
    before: list[dict[str, Any]] | None,
    after: list[dict[str, Any]] | None,
    process: str = "",
    url: str = "",
) -> dict[str, Any] | None:
    """주소를 열기 전(`before`)·후(`after`) 창 목록에서 방금 열린 브라우저 창을 고른다.

    창 하나는 `hwnd`, `title`, `process`, `minimized`, 그리고 있으면 `z`(화면 맨 앞이 0)·
    `foreground`(지금 앞 창) 를 담는다. 프로필 창이 여러 개 떠 있어도,

    - 열기 전에는 없던 창(새로 뜬 프로필 창)              +100
    - 열기 전과 달리 앞으로 올라온 창(이미 있던 창에 탭)  +60
    - 화면 맨 앞에 가까운 창                              +30 까지
    - 창 제목에 주소의 호스트·경로 조각이 있는 창         +50

    순으로 점수를 매겨 가장 높은 창을 돌려준다. 후보가 없으면 None.
    """
    before_items = [item for item in (before or []) if isinstance(item, dict)]
    before_hwnds = {int(item.get("hwnd") or 0) for item in before_items}
    before_front = 0
    for item in before_items:
        if item.get("foreground"):
            before_front = int(item.get("hwnd") or 0)
            break
    wanted = str(process or "").strip().lower()
    keywords = _title_keywords(url)

    best: tuple[int, int, int, dict[str, Any]] | None = None
    for index, item in enumerate(after or []):
        if not isinstance(item, dict):
            continue
        hwnd = int(item.get("hwnd") or 0)
        title = str(item.get("title") or "").strip()
        if not hwnd or not title:
            continue
        proc = str(item.get("process") or "").strip().lower()
        if wanted:
            if proc != wanted:
                continue
            score = 40
        elif proc in BROWSER_PROCESSES:
            score = 20
        else:
            continue
        if hwnd not in before_hwnds:
            score += 100
        if item.get("foreground") and hwnd != before_front:
            score += 60
        z = item.get("z")
        z_index = int(z) if isinstance(z, (int, float)) else index
        score += max(0, 30 - max(0, z_index))
        if keywords and any(keyword in title.lower() for keyword in keywords):
            score += 50
        if item.get("minimized"):
            score -= 10  # 앞으로 가져오면 복원되지만, 최소화되지 않은 창을 먼저 고른다.
        candidate = (score, -z_index, hwnd, item)
        if best is None or candidate[:3] > best[:3]:
            best = candidate
    return best[3] if best else None


def _before_item(hwnd: int, before: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    for item in before or []:
        if isinstance(item, dict) and int(item.get("hwnd") or 0) == hwnd:
            return item
    return None


def _is_already_in_front(target: dict[str, Any], before: list[dict[str, Any]] | None) -> bool:
    """방금 연 창이 이미 화면 맨 앞에 있는지 — 그렇다면 앞으로 가져올 필요가 없다.

    열기 전부터 있던 창이 그대로 앞에 있으면, 주소가 아직 열리는 중일 수 있으므로
    "이미 앞" 으로 보지 않고 한 번 더 확인한다(새 창·올라온 창일 때만 인정).
    """
    if not target.get("foreground") or target.get("minimized"):
        return False
    hwnd = int(target.get("hwnd") or 0)
    if not hwnd:
        return False
    if _before_item(hwnd, before) is None:
        return True
    front = next(
        (int(item.get("hwnd") or 0) for item in (before or []) if isinstance(item, dict) and item.get("foreground")),
        0,
    )
    return hwnd != front


def _looks_unchanged(target: dict[str, Any], before: list[dict[str, Any]] | None) -> bool:
    """열기 전 그대로인 창인지 — 새 탭이 아직 안 열린 것으로 보고 조금 더 기다린다.

    크롬 창 제목은 지금 보고 있는 탭 제목을 따라가므로, 새 탭이 열리면 제목이 바뀝니다.
    """
    item = _before_item(int(target.get("hwnd") or 0), before)
    if item is None:
        return False
    return str(item.get("title") or "").strip().lower() == str(target.get("title") or "").strip().lower()


def focus_after_open(
    process: str,
    url: str,
    before: list[dict[str, Any]] | None,
    snapshot: Callable[[], list[dict[str, Any]]],
    activate: Callable[[int, dict[str, Any]], bool | None],
    settle: float = FOCUS_SETTLE,
    attempts: int = FOCUS_ATTEMPTS,
    interval: float = FOCUS_INTERVAL,
    sleep: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """주소를 연 브라우저 창을 잠깐 기다렸다가 앞으로 가져온다.

    `snapshot()` 은 지금 창 목록을, `activate(hwnd, 창)` 은 그 창을 앞으로 가져와
    성공했는지 돌려준다. 창이 아직 안 떴으면 `interval` 간격으로 `attempts` 번까지
    다시 확인한다. 실패해도 예외를 올리지 않고 `ok: False` 와 이유를 돌려준다
    (창 포커스 때문에 주소 열기 단계가 실패하면 안 된다).
    """
    waiter = sleep or time.sleep
    if settle and float(settle) > 0:
        waiter(float(settle))

    total = max(1, int(attempts))
    target: dict[str, Any] | None = None
    tried = 0
    last_error = ""
    for attempt in range(1, total + 1):
        try:
            windows = snapshot() or []
        except Exception as exc:  # noqa: BLE001 - 창 목록을 못 읽어도 주소는 열려 있다
            windows = []
            last_error = str(exc)
        target = pick_browser_window(before, windows, process, url)
        if target and _is_already_in_front(target, before):
            title = str(target.get("title") or "")
            return {
                "ok": True,
                "hwnd": int(target.get("hwnd") or 0),
                "title": title,
                "process": str(target.get("process") or ""),
                "attempt": attempt,
                "message": f"'{title}' 창은 이미 앞에 있습니다.",
            }
        if target and attempt < total:
            # 열기 전 그대로인 창만 보이면, 새 창·새 탭이 뜰 때까지 조금 더 기다린다.
            if _looks_unchanged(target, before):
                waiter(float(interval))
                continue
        if target:
            hwnd = int(target.get("hwnd") or 0)
            tried += 1
            try:
                ok = bool(activate(hwnd, target))
            except Exception as exc:  # noqa: BLE001
                ok = False
                last_error = str(exc)
            if ok:
                title = str(target.get("title") or "")
                return {
                    "ok": True,
                    "hwnd": hwnd,
                    "title": title,
                    "process": str(target.get("process") or ""),
                    "attempt": attempt,
                    "message": f"'{title}' 창을 앞으로 가져왔습니다.",
                }
            if tried >= 3:
                break
        if attempt < total:
            waiter(float(interval))

    if target:
        title = str(target.get("title") or "")
        return {
            "ok": False,
            "hwnd": int(target.get("hwnd") or 0),
            "title": title,
            "process": str(target.get("process") or ""),
            "message": (
                f"주소는 열었지만 '{title}' 창을 앞으로 가져오지 못했습니다. "
                "다른 창이 전체 화면인지 확인해 주세요."
            ),
        }
    reason = "브라우저 창을 찾지 못했습니다."
    if last_error:
        reason += f" ({last_error.splitlines()[0]})"
    return {"ok": False, "hwnd": 0, "title": "", "process": "", "message": reason}


def open_url(
    url: str,
    browser: str,
    profile: str = "",
    profile_name: str = "",
    env: dict[str, str] | None = None,
    focus: Callable[[str, str], dict[str, Any] | None] | None = None,
) -> dict[str, Any]:
    """고른 브라우저·프로필로 주소를 연다.

    창이 닫혀 있으면 그 프로필 창을 새로 띄우고, 이미 켜져 있으면 그 프로필 창에
    새 탭으로 열린다(크롬 자체 동작).

    `focus(process, url)` 를 주면 연 뒤에 그 함수로 새로 열린 창을 앞으로 가져온다
    (Windows 백엔드가 넘긴다). 포커스가 실패해도 주소 열기는 성공으로 남는다.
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
    message = f"{where}에 새 탭으로 열었습니다."
    focused: dict[str, Any] | None = None
    if focus is not None:
        try:
            focused = focus(str(spec["process"]), str(url))
        except Exception as exc:  # noqa: BLE001 - 창 포커스 실패가 주소 열기를 막지 않는다
            focused = {"ok": False, "message": f"창을 앞으로 가져오지 못했습니다: {exc}"}
        if focused:
            if focused.get("ok"):
                message += " 창을 앞으로 가져왔습니다."
            elif focused.get("message"):
                message += " " + str(focused["message"])
    return {
        "ok": True,
        "browser": browser,
        "profile": directory,
        "exe": executable,
        "focus": focused,
        "message": message,
    }
