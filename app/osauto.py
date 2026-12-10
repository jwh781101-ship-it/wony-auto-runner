"""Windows OS 자동화 — 프로그램 실행 · 화면 좌표 클릭 · 키보드 입력.

무거운 의존성 없이 표준 라이브러리(ctypes)만 쓴다.
Windows 가 아니면 명확한 오류를 돌려준다(개발·테스트 환경 보호).
"""

from __future__ import annotations

import ctypes
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .paths import IS_WINDOWS
from .util import LOG

# ---------------------------------------------------------------- Windows API

_ULONG_PTR = ctypes.c_size_t

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040

VK = {
    "CTRL": 0x11,
    "CONTROL": 0x11,
    "ALT": 0x12,
    "SHIFT": 0x10,
    "WIN": 0x5B,
    "ENTER": 0x0D,
    "RETURN": 0x0D,
    "TAB": 0x09,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "SPACE": 0x20,
    "BACKSPACE": 0x08,
    "DELETE": 0x2E,
    "DEL": 0x2E,
    "INSERT": 0x2D,
    "HOME": 0x24,
    "END": 0x23,
    "PAGEUP": 0x21,
    "PAGEDOWN": 0x22,
    "UP": 0x26,
    "DOWN": 0x28,
    "LEFT": 0x25,
    "RIGHT": 0x27,
    "CAPSLOCK": 0x14,
    "PRINTSCREEN": 0x2C,
}


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_ulong),
        ("wParamL", ctypes.c_ushort),
        ("wParamH", ctypes.c_ushort),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", ctypes.c_ulong), ("u", _INPUTUNION)]


_user32 = None
if IS_WINDOWS:  # pragma: no cover - Windows 전용
    try:
        _user32 = ctypes.WinDLL("user32", use_last_error=True)
    except Exception as exc:  # noqa: BLE001
        LOG.warning("user32 load failed: %s", exc)
        _user32 = None


def _require_windows() -> None:
    if not IS_WINDOWS or _user32 is None:
        raise RuntimeError("화면 클릭·키보드 입력은 Windows PC 에서만 동작합니다.")


def _send_inputs(inputs: list) -> None:
    _require_windows()
    count = len(inputs)
    array = (_INPUT * count)(*inputs)
    sent = _user32.SendInput(count, array, ctypes.sizeof(_INPUT))
    if sent != count:
        raise RuntimeError(f"입력 전송 실패({sent}/{count}) — 관리자 권한이 있는 창인지 확인해 주세요.")


def _key(vk: int, up: bool = False) -> "_INPUT":
    item = _INPUT()
    item.type = INPUT_KEYBOARD
    item.ki = _KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP if up else 0, time=0, dwExtraInfo=0)
    return item


def _unicode_char(ch: str) -> list:
    code = ord(ch)
    down = _INPUT()
    down.type = INPUT_KEYBOARD
    down.ki = _KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=0)
    up = _INPUT()
    up.type = INPUT_KEYBOARD
    up.ki = _KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)
    return [down, up]


def pointer_position() -> dict[str, Any]:
    """현재 마우스 커서 좌표를 읽는다(🖱️ 위치 찍기)."""
    if not IS_WINDOWS or _user32 is None:
        return {"ok": False, "message": "마우스 위치는 Windows PC 에서만 읽을 수 있습니다.", "x": None, "y": None}
    class _POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    point = _POINT()
    if not _user32.GetCursorPos(ctypes.byref(point)):
        return {"ok": False, "message": "커서 위치를 읽지 못했습니다.", "x": None, "y": None}
    return {"ok": True, "x": int(point.x), "y": int(point.y)}


def move_to(x: int, y: int) -> None:
    _require_windows()
    _user32.SetCursorPos(int(x), int(y))


def screen_click(x: int | float, y: int | float, button: str = "left") -> dict[str, Any]:
    """화면 좌표를 클릭한다(좌클릭/더블클릭/우클릭)."""
    _require_windows()
    px, py = int(x), int(y)
    if px < 0 or py < 0:
        raise RuntimeError("클릭 좌표가 비어 있습니다. 마우스 위치 찍기로 좌표를 넣어 주세요.")
    _user32.SetCursorPos(px, py)
    time.sleep(0.12)
    mode = (button or "left").lower()
    if mode in ("right", "우클릭", "r"):
        _mouse(MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP)
    elif mode in ("double", "더블", "더블클릭"):
        _mouse(MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, clicks=2)
    elif mode in ("middle", "휠클릭"):
        _mouse(MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP)
    else:
        _mouse(MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP)
    return {"ok": True, "x": px, "y": py, "button": mode}


def _mouse(down: int, up: int, clicks: int = 1) -> None:
    for _ in range(max(1, clicks)):
        _user32.mouse_event(down, 0, 0, 0, 0)
        _user32.mouse_event(up, 0, 0, 0, 0)
        time.sleep(0.08)


def type_text(text: str, interval_ms: int = 12) -> dict[str, Any]:
    """글자를 키보드로 입력한다(한글·특수문자 포함, SendInput 유니코드)."""
    _require_windows()
    value = str(text or "")
    for ch in value:
        if ch == "\n":
            _send_inputs([_key(VK["ENTER"]), _key(VK["ENTER"], up=True)])
        elif ch == "\t":
            _send_inputs([_key(VK["TAB"]), _key(VK["TAB"], up=True)])
        else:
            _send_inputs(_unicode_char(ch))
        if interval_ms:
            time.sleep(max(0, interval_ms) / 1000.0)
    return {"ok": True, "length": len(value)}


def press_keys(keys: str) -> dict[str, Any]:
    """`Enter`, `Tab`, `Ctrl+S`, `Alt+F4`, `Ctrl+Shift+T` 같은 키/단축키를 누른다."""
    _require_windows()
    sequence = [part for part in str(keys or "").split("+") if part.strip()]
    if not sequence:
        raise RuntimeError("누를 키가 비어 있습니다.")
    codes: list[int] = []
    for part in sequence:
        token = part.strip().upper()
        if token in VK:
            codes.append(VK[token])
        elif len(token) == 1:
            codes.append(ord(token))
        elif token.startswith("F") and token[1:].isdigit() and 1 <= int(token[1:]) <= 24:
            codes.append(0x70 + int(token[1:]) - 1)
        else:
            raise RuntimeError(f"모르는 키 이름입니다: {part}")
    for code in codes:
        _send_inputs([_key(code)])
    for code in reversed(codes):
        _send_inputs([_key(code, up=True)])
    return {"ok": True, "keys": "+".join(sequence)}


def launch_app(path: str, args: str = "", cwd: str = "", wait: bool = False, wait_seconds: int = 20) -> dict[str, Any]:
    """프로그램(.exe)을 실행한다. wait=True 면 wait_seconds 동안 기다린다(끝나지 않아도 계속 진행)."""
    target = str(path or "").strip().strip('"')
    if not target:
        raise RuntimeError("실행할 프로그램 경로가 비어 있습니다.")
    resolved = Path(os.path.expandvars(target)).expanduser()
    if not resolved.exists():
        raise RuntimeError(f"프로그램을 찾지 못했습니다: {target}")
    argument_list = shlex.split(args, posix=not IS_WINDOWS) if args else []
    workdir = str(Path(cwd).expanduser()) if cwd else None
    LOG.info("launch: %s %s", resolved, argument_list)
    if IS_WINDOWS:
        process = subprocess.Popen([str(resolved), *argument_list], cwd=workdir)
    else:
        process = subprocess.Popen([str(resolved), *argument_list], cwd=workdir)
    message = f"실행했습니다: {resolved.name}"
    if wait:
        limit = max(1, int(wait_seconds or 20))
        try:
            code = process.wait(timeout=limit)
            message = f"프로그램이 {code}번 코드로 끝났습니다: {resolved.name}"
        except subprocess.TimeoutExpired:
            message = f"실행했습니다(계속 실행 중, {limit}초 기다림): {resolved.name}"
    else:
        time.sleep(0.6)
    return {"ok": True, "pid": process.pid, "message": message}


def default_download_name(url: str) -> str:
    name = os.path.basename(str(url).split("?")[0].rstrip("/")) or "download"
    return name
