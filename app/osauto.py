"""Windows PC 자동화 — 주소 열기 · 창 앞으로 · 화면 클릭 · 키보드 입력.

- 표준 라이브러리(ctypes)와 Pillow 만 쓴다. pywin32 설치가 필요 없다.
- Windows 가 아니면 `NullBackend` 가 친절한 오류를 돌려준다(개발·테스트 보호).
- 엔진은 `Backend` 인터페이스만 알기 때문에 테스트에서는 가짜 백엔드를 끼워 쓸 수 있다.
"""

from __future__ import annotations

import base64
import ctypes
import io
import os
import shlex
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any

from . import chrome as chrome_profiles
from .paths import IS_WINDOWS
from .util import LOG

# ---------------------------------------------------------------- 공통 상수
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
MOUSEEVENTF_WHEEL = 0x0800

SW_HIDE = 0
SW_SHOWNORMAL = 1
SW_RESTORE = 9
SW_MAXIMIZE = 3
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
DWMWA_CLOAKED = 14

VK = {
    "CTRL": 0x11, "CONTROL": 0x11, "ALT": 0x12, "SHIFT": 0x10, "WIN": 0x5B,
    "ENTER": 0x0D, "RETURN": 0x0D, "TAB": 0x09, "ESC": 0x1B, "ESCAPE": 0x1B,
    "SPACE": 0x20, "BACKSPACE": 0x08, "DELETE": 0x2E, "DEL": 0x2E,
    "INSERT": 0x2D, "HOME": 0x24, "END": 0x23, "PAGEUP": 0x21, "PAGEDOWN": 0x22,
    "UP": 0x26, "DOWN": 0x28, "LEFT": 0x25, "RIGHT": 0x27,
    "CAPSLOCK": 0x14, "PRINTSCREEN": 0x2C,
    "엔터": 0x0D, "탭": 0x09, "스페이스": 0x20, "지우기": 0x2E,
}

_ULONG_PTR = ctypes.c_size_t

if IS_WINDOWS:  # pragma: no cover - Windows 전용
    from ctypes import wintypes as _wt

    WNDENUMPROC = ctypes.WINFUNCTYPE(_wt.BOOL, _wt.HWND, _wt.LPARAM)
else:
    WNDENUMPROC = None  # type: ignore[assignment]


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


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


def _key(vk: int, up: bool = False) -> "_INPUT":
    item = _INPUT()
    item.type = INPUT_KEYBOARD
    item.ki = _KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP if up else 0, time=0, dwExtraInfo=0)
    return item


def _unicode_unit(code: int) -> list:
    down = _INPUT()
    down.type = INPUT_KEYBOARD
    down.ki = _KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=0)
    up = _INPUT()
    up.type = INPUT_KEYBOARD
    up.ki = _KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)
    return [down, up]


class Backend:
    """엔진이 쓰는 PC 조작 인터페이스."""

    name = "abstract"
    platform = "unknown"
    supports_dialog = False

    def pointer_position(self) -> dict[str, Any]:
        raise NotImplementedError

    def screen_click(self, x: int, y: int, button: str = "left") -> dict[str, Any]:
        raise NotImplementedError

    def scroll(self, delta: int = -360, x: int | None = None, y: int | None = None) -> dict[str, Any]:
        raise NotImplementedError

    def type_text(self, text: str, interval_ms: int = 12) -> dict[str, Any]:
        raise NotImplementedError

    def paste_text(self, text: str) -> dict[str, Any]:
        raise NotImplementedError

    def press_keys(self, keys: str) -> dict[str, Any]:
        raise NotImplementedError

    def launch_app(self, path: str, args: str = "", cwd: str = "", wait: bool = False, wait_seconds: int = 20) -> dict[str, Any]:
        raise NotImplementedError

    def open_url(
        self, url: str, browser: str = "auto", profile: str = "", profile_name: str = ""
    ) -> dict[str, Any]:
        raise NotImplementedError

    def list_windows(self) -> list[dict[str, Any]]:
        return []

    def focus_window(self, query: str, maximize: bool = True) -> dict[str, Any]:
        raise NotImplementedError

    def capture_thumb(self, x: int, y: int, radius: int = 70) -> str | None:
        return None

    def continue_dialog(self, message: str, title: str) -> bool:
        """사람이 [확인]을 누를 때까지 기다리는 팝업. 지원하지 않으면 False."""
        return False

    def close_continue_dialog(self, title: str) -> None:
        return None

    def screen_size(self) -> tuple[int, int] | None:
        return None

    def beep(self) -> None:
        return None


# ------------------------------------------------------------------ Windows 구현
if IS_WINDOWS:  # pragma: no cover - Windows 전용

    class WindowsBackend(Backend):
        name = "windows"
        platform = "windows"
        supports_dialog = True

        def __init__(self) -> None:
            self.user32 = ctypes.WinDLL("user32", use_last_error=True)
            self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            try:
                self.dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
            except Exception:  # noqa: BLE001
                self.dwmapi = None
            self._declare()
            self._dpi_aware()

        # ---------------------------------------------------------- 초기화
        def _dpi_aware(self) -> None:
            """좌표·화면 캡처가 같은 픽셀 기준을 쓰도록 DPI 인식을 켠다."""
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
                return
            except Exception:  # noqa: BLE001
                pass
            try:
                self.user32.SetProcessDPIAware()
            except Exception:  # noqa: BLE001
                pass

        def _declare(self) -> None:
            from ctypes import wintypes

            u = self.user32
            k = self.kernel32
            u.GetForegroundWindow.restype = wintypes.HWND
            u.GetForegroundWindow.argtypes = []
            u.GetDesktopWindow.restype = wintypes.HWND
            u.GetShellWindow.restype = wintypes.HWND
            u.SetForegroundWindow.argtypes = [wintypes.HWND]
            u.SetForegroundWindow.restype = wintypes.BOOL
            u.BringWindowToTop.argtypes = [wintypes.HWND]
            u.BringWindowToTop.restype = wintypes.BOOL
            u.SetFocus.argtypes = [wintypes.HWND]
            u.SetFocus.restype = wintypes.HWND
            u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
            u.ShowWindow.restype = wintypes.BOOL
            u.IsWindowVisible.argtypes = [wintypes.HWND]
            u.IsWindowVisible.restype = wintypes.BOOL
            u.IsIconic.argtypes = [wintypes.HWND]
            u.IsIconic.restype = wintypes.BOOL
            u.IsZoomed.argtypes = [wintypes.HWND]
            u.IsZoomed.restype = wintypes.BOOL
            u.GetWindowTextLengthW.argtypes = [wintypes.HWND]
            u.GetWindowTextLengthW.restype = ctypes.c_int
            u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
            u.GetWindowTextW.restype = ctypes.c_int
            u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(_RECT)]
            u.GetWindowRect.restype = wintypes.BOOL
            u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
            u.GetWindowThreadProcessId.restype = wintypes.DWORD
            u.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
            u.AttachThreadInput.restype = wintypes.BOOL
            u.GetCursorPos.argtypes = [ctypes.POINTER(_POINT)]
            u.GetCursorPos.restype = wintypes.BOOL
            u.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
            u.SetCursorPos.restype = wintypes.BOOL
            u.GetSystemMetrics.argtypes = [ctypes.c_int]
            u.GetSystemMetrics.restype = ctypes.c_int
            u.MessageBeep.argtypes = [wintypes.UINT]
            u.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
            u.EnumWindows.restype = wintypes.BOOL
            if self.dwmapi is not None:
                self.dwmapi.DwmGetWindowAttribute.argtypes = [
                    wintypes.HWND, wintypes.DWORD, ctypes.POINTER(ctypes.c_int), wintypes.DWORD
                ]
                self.dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
            u.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
            u.MessageBoxW.restype = ctypes.c_int
            u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
            u.FindWindowW.restype = wintypes.HWND
            u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            u.PostMessageW.restype = wintypes.BOOL
            try:
                u.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
                u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
                self._get_exstyle = lambda hwnd: u.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
            except AttributeError:
                u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
                u.GetWindowLongW.restype = ctypes.c_long
                self._get_exstyle = lambda hwnd: u.GetWindowLongW(hwnd, GWL_EXSTYLE)
            k.GetCurrentThreadId.restype = wintypes.DWORD
            k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            k.OpenProcess.restype = wintypes.HANDLE
            k.QueryFullProcessImageNameW.argtypes = [
                wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
            ]
            k.QueryFullProcessImageNameW.restype = wintypes.BOOL
            k.CloseHandle.argtypes = [wintypes.HANDLE]
            k.CloseHandle.restype = wintypes.BOOL

        # ---------------------------------------------------------- 공통
        def _require(self) -> None:
            if not IS_WINDOWS:
                raise RuntimeError("이 기능은 Windows PC 에서만 동작합니다.")

        def _send(self, inputs: list) -> None:
            self._require()
            count = len(inputs)
            array = (_INPUT * count)(*inputs)
            sent = self.user32.SendInput(count, array, ctypes.sizeof(_INPUT))
            if sent != count:
                raise RuntimeError(
                    f"키보드/마우스 입력이 차단되었습니다({sent}/{count}). "
                    "관리자 권한으로 실행 중인 창이면 WonyAutoRunner 도 관리자 권한으로 실행해 주세요."
                )

        def _process_name(self, hwnd: int) -> str:
            pid = ctypes.c_ulong(0)
            self.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if not pid.value:
                return ""
            handle = self.kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
            if not handle:
                return ""
            try:
                size = ctypes.c_ulong(1024)
                buffer = ctypes.create_unicode_buffer(1024)
                if self.kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                    return os.path.basename(buffer.value)
            finally:
                self.kernel32.CloseHandle(handle)
            return ""

        # ---------------------------------------------------------- 마우스
        def pointer_position(self) -> dict[str, Any]:
            self._require()
            point = _POINT()
            if not self.user32.GetCursorPos(ctypes.byref(point)):
                return {"ok": False, "x": None, "y": None, "message": "마우스 위치를 읽지 못했습니다."}
            size = self.screen_size()
            return {
                "ok": True,
                "x": int(point.x),
                "y": int(point.y),
                "screen": {"width": size[0], "height": size[1]} if size else None,
            }

        def screen_size(self) -> tuple[int, int] | None:
            try:
                width = int(self.user32.GetSystemMetrics(0))
                height = int(self.user32.GetSystemMetrics(1))
                return (width, height) if width and height else None
            except Exception:  # noqa: BLE001
                return None

        def move_to(self, x: int, y: int) -> None:
            self._require()
            self.user32.SetCursorPos(int(x), int(y))

        def screen_click(self, x: int, y: int, button: str = "left") -> dict[str, Any]:
            self._require()
            px, py = int(x), int(y)
            if px < 0 or py < 0:
                raise RuntimeError("클릭 좌표가 비어 있습니다. [🎯 위치 찍기]로 좌표를 넣어 주세요.")
            self.user32.SetCursorPos(px, py)
            time.sleep(0.12)
            mode = (button or "left").lower()
            if mode == "right":
                self._mouse(MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP)
            elif mode == "middle":
                self._mouse(MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP)
            elif mode == "double":
                self._mouse(MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, clicks=2)
            else:
                self._mouse(MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP)
            return {"ok": True, "x": px, "y": py, "button": mode}

        def _mouse(self, down: int, up: int, clicks: int = 1) -> None:
            for _ in range(max(1, clicks)):
                self.user32.mouse_event(down, 0, 0, 0, 0)
                self.user32.mouse_event(up, 0, 0, 0, 0)
                time.sleep(0.08)

        def scroll(self, delta: int = -360, x: int | None = None, y: int | None = None) -> dict[str, Any]:
            self._require()
            px = int(x or 0)
            py = int(y or 0)
            if px > 0 or py > 0:
                self.user32.SetCursorPos(px, py)
                time.sleep(0.06)
            total = int(delta or -360)
            sign = 1 if total >= 0 else -1
            remaining = abs(total)
            while remaining > 0:
                chunk = min(120, remaining) * sign
                dw = ctypes.c_uint32(chunk).value
                self.user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, dw, 0)
                remaining -= abs(chunk)
                if remaining > 0:
                    time.sleep(0.015)
            return {"ok": True, "delta": total, "x": px, "y": py}

        # ---------------------------------------------------------- 키보드
        def type_text(self, text: str, interval_ms: int = 12) -> dict[str, Any]:
            self._require()
            value = str(text or "")
            data = value.encode("utf-16-le")
            count = 0
            index = 0
            while index < len(data):
                code = data[index] | (data[index + 1] << 8)
                index += 2
                if code == 0x000D:  # \r — \r\n 이면 다음 \n 에서 Enter
                    continue
                if code == 0x000A:
                    self._send([_key(VK["ENTER"]), _key(VK["ENTER"], up=True)])
                elif code == 0x0009:
                    self._send([_key(VK["TAB"]), _key(VK["TAB"], up=True)])
                else:
                    self._send(_unicode_unit(code))
                count += 1
                if interval_ms:
                    time.sleep(max(0, int(interval_ms)) / 1000.0)
            return {"ok": True, "length": len(value), "chars": count}

        def press_keys(self, keys: str) -> dict[str, Any]:
            self._require()
            sequence = [part.strip() for part in str(keys or "").split("+") if part.strip()]
            if not sequence:
                raise RuntimeError("누를 키가 비어 있습니다.")
            codes: list[int] = []
            for part in sequence:
                token = part.upper()
                if token in VK:
                    codes.append(VK[token])
                elif len(token) == 1:
                    codes.append(ord(token))
                elif token.startswith("F") and token[1:].isdigit() and 1 <= int(token[1:]) <= 24:
                    codes.append(0x70 + int(token[1:]) - 1)
                else:
                    raise RuntimeError(f"모르는 키 이름입니다: {part}")
            for code in codes:
                self._send([_key(code)])
            for code in reversed(codes):
                self._send([_key(code, up=True)])
            return {"ok": True, "keys": "+".join(sequence)}

        # ---------------------------------------------------------- 클립보드
        def _set_clipboard(self, text: str) -> None:
            u = self.user32
            k = self.kernel32
            k.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
            k.GlobalAlloc.restype = ctypes.c_void_p
            k.GlobalLock.argtypes = [ctypes.c_void_p]
            k.GlobalLock.restype = ctypes.c_void_p
            k.GlobalUnlock.argtypes = [ctypes.c_void_p]
            k.GlobalUnlock.restype = ctypes.c_bool
            k.GlobalFree.argtypes = [ctypes.c_void_p]
            k.GlobalFree.restype = ctypes.c_void_p
            u.OpenClipboard.argtypes = [ctypes.c_void_p]
            u.OpenClipboard.restype = ctypes.c_bool
            u.EmptyClipboard.restype = ctypes.c_bool
            u.CloseClipboard.restype = ctypes.c_bool
            u.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
            u.SetClipboardData.restype = ctypes.c_void_p
            data = text.encode("utf-16-le") + b"\x00\x00"
            if not u.OpenClipboard(None):
                raise RuntimeError("클립보드를 열지 못했습니다. 잠시 뒤 다시 시도해 주세요.")
            try:
                u.EmptyClipboard()
                handle = k.GlobalAlloc(0x0042, len(data))  # GMEM_MOVEABLE | GMEM_ZEROINIT
                if not handle:
                    raise RuntimeError("클립보드 메모리를 만들지 못했습니다.")
                pointer = k.GlobalLock(handle)
                if not pointer:
                    k.GlobalFree(handle)
                    raise RuntimeError("클립보드 메모리를 잠그지 못했습니다.")
                try:
                    ctypes.memmove(pointer, data, len(data))
                finally:
                    k.GlobalUnlock(handle)
                if not u.SetClipboardData(13, handle):  # CF_UNICODETEXT
                    k.GlobalFree(handle)
                    raise RuntimeError("클립보드에 글자를 넣지 못했습니다.")
            finally:
                u.CloseClipboard()

        def _get_clipboard(self) -> str:
            u = self.user32
            k = self.kernel32
            u.OpenClipboard.argtypes = [ctypes.c_void_p]
            u.OpenClipboard.restype = ctypes.c_bool
            u.GetClipboardData.argtypes = [ctypes.c_uint]
            u.GetClipboardData.restype = ctypes.c_void_p
            u.CloseClipboard.restype = ctypes.c_bool
            k.GlobalLock.argtypes = [ctypes.c_void_p]
            k.GlobalLock.restype = ctypes.c_void_p
            k.GlobalUnlock.argtypes = [ctypes.c_void_p]
            if not u.OpenClipboard(None):
                return ""
            try:
                handle = u.GetClipboardData(13)
                if not handle:
                    return ""
                pointer = k.GlobalLock(handle)
                if not pointer:
                    return ""
                try:
                    return ctypes.wstring_at(pointer)
                finally:
                    k.GlobalUnlock(handle)
            finally:
                u.CloseClipboard()

        def paste_text(self, text: str) -> dict[str, Any]:
            self._require()
            value = str(text or "")
            previous = self._get_clipboard()
            self._set_clipboard(value)
            time.sleep(0.05)
            self.press_keys("Ctrl+V")
            time.sleep(0.15)
            try:
                self._set_clipboard(previous)
            except Exception:  # noqa: BLE001 - 복구 실패는 무시
                pass
            return {"ok": True, "length": len(value), "method": "paste"}

        # ---------------------------------------------------------- 창
        def list_windows(self) -> list[dict[str, Any]]:
            self._require()
            from ctypes import wintypes

            windows: list[dict[str, Any]] = []
            own_pid = os.getpid()
            try:
                foreground_hwnd = int(self.user32.GetForegroundWindow() or 0)
            except Exception:  # noqa: BLE001
                foreground_hwnd = 0

            @WNDENUMPROC
            def callback(hwnd, _lparam):  # noqa: ANN001
                try:
                    hwnd_int = int(hwnd or 0)
                    if not hwnd_int or not self.user32.IsWindowVisible(hwnd_int):
                        return True
                    length = self.user32.GetWindowTextLengthW(hwnd_int)
                    if length <= 0:
                        return True
                    buffer = ctypes.create_unicode_buffer(length + 1)
                    self.user32.GetWindowTextW(hwnd_int, buffer, length + 1)
                    title = buffer.value.strip()
                    if not title or title in ("Program Manager", "Default IME", "MSCTFIME UI"):
                        return True
                    if self._get_exstyle(hwnd_int) & WS_EX_TOOLWINDOW:
                        return True
                    if self.dwmapi is not None:
                        cloaked = ctypes.c_int(0)
                        try:
                            result = self.dwmapi.DwmGetWindowAttribute(
                                hwnd_int, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
                            )
                            if result == 0 and cloaked.value:
                                return True
                        except Exception:  # noqa: BLE001
                            pass
                    rect = _RECT()
                    if not self.user32.GetWindowRect(hwnd_int, ctypes.byref(rect)):
                        return True
                    if rect.right - rect.left <= 0 or rect.bottom - rect.top <= 0:
                        return True
                    pid = ctypes.c_ulong(0)
                    self.user32.GetWindowThreadProcessId(hwnd_int, ctypes.byref(pid))
                    if pid.value == own_pid:
                        return True
                    windows.append(
                        {
                            "hwnd": hwnd_int,
                            "title": title,
                            "process": self._process_name(hwnd_int),
                            "minimized": bool(self.user32.IsIconic(hwnd_int)),
                            "maximized": bool(self.user32.IsZoomed(hwnd_int)),
                            "foreground": hwnd_int == foreground_hwnd,
                        }
                    )
                except Exception:  # noqa: BLE001 - 창 하나가 실패해도 목록은 계속
                    pass
                return True

            self.user32.EnumWindows(callback, 0)
            # EnumWindows 는 화면 맨 앞(Z 순서)부터 훑기 때문에 지금 순서가 곧 겹친 순서다.
            # 주소를 연 뒤 어느 창이 앞으로 올라왔는지 비교할 수 있게 번호를 남긴다.
            for position, item in enumerate(windows):
                item["z"] = position
            windows.sort(key=lambda item: item["title"].lower())
            return windows

        def _find_window(self, query: str) -> dict[str, Any] | None:
            needle = str(query or "").strip().lower()
            if not needle:
                return None
            best: tuple[int, dict[str, Any]] | None = None
            for item in self.list_windows():
                title = item["title"].lower()
                process = str(item.get("process") or "").lower()
                stem = os.path.splitext(process)[0]
                if title == needle:
                    score = 100
                elif title.startswith(needle):
                    score = 80
                elif needle in title:
                    score = 60
                elif stem == needle:
                    score = 50
                elif needle in process:
                    score = 40
                else:
                    continue
                if best is None or score > best[0]:
                    best = (score, item)
            return best[1] if best else None

        def focus_window(self, query: str, maximize: bool = True) -> dict[str, Any]:
            self._require()
            target = self._find_window(query)
            if not target:
                titles = ", ".join(item["title"] for item in self.list_windows()[:8])
                raise RuntimeError(
                    f"'{query}' 창을 찾지 못했습니다. 지금 열려 있는 창: {titles or '(없음)'}"
                )
            hwnd = int(target["hwnd"])
            ok = self._activate_hwnd(hwnd, maximize=maximize)
            return {
                "ok": ok,
                "hwnd": hwnd,
                "title": target["title"],
                "process": target.get("process") or "",
                "maximized": bool(maximize),
                "message": (
                    f"'{target['title']}' 창을 앞으로 가져왔습니다."
                    if ok
                    else f"'{target['title']}' 창을 찾았지만 앞으로 가져오지 못했습니다. 다른 창이 전체 화면인지 확인해 주세요."
                ),
            }

        def _activate_hwnd(self, hwnd: int, maximize: bool | None = None) -> bool:
            """창을 앞으로 가져온다(최소화면 복원). `maximize` 가 None 이면 크기는 그대로 둔다."""
            self._require()
            hwnd = int(hwnd or 0)
            if not hwnd:
                return False
            u = self.user32
            if u.IsIconic(hwnd):
                u.ShowWindow(hwnd, SW_RESTORE)
                time.sleep(0.15)
            if maximize is True:
                u.ShowWindow(hwnd, SW_MAXIMIZE)
            elif maximize is False:
                u.ShowWindow(hwnd, SW_SHOWNORMAL)

            foreground = u.GetForegroundWindow()
            fg_thread = u.GetWindowThreadProcessId(foreground, None) if foreground else 0
            current_thread = self.kernel32.GetCurrentThreadId()
            target_thread = u.GetWindowThreadProcessId(hwnd, None)
            attached: list[tuple[int, int]] = []
            try:
                for left, right in ((current_thread, fg_thread), (current_thread, target_thread)):
                    if left and right and left != right:
                        if u.AttachThreadInput(left, right, True):
                            attached.append((left, right))
                # 포그라운드 잠금을 풀기 위해 Alt 키를 살짝 눌렀다 뗀다.
                u.keybd_event(VK["ALT"], 0, 0, 0)
                u.keybd_event(VK["ALT"], 0, KEYEVENTF_KEYUP, 0)
                u.BringWindowToTop(hwnd)
                u.SetForegroundWindow(hwnd)
                u.SetFocus(hwnd)
            except Exception as exc:  # noqa: BLE001
                LOG.warning("focus attempt failed: %s", exc)
            finally:
                for left, right in reversed(attached):
                    try:
                        u.AttachThreadInput(left, right, False)
                    except Exception:  # noqa: BLE001
                        pass

            ok = False
            for _ in range(12):
                if int(u.GetForegroundWindow() or 0) == hwnd:
                    ok = True
                    break
                time.sleep(0.08)
                try:
                    u.SetForegroundWindow(hwnd)
                except Exception:  # noqa: BLE001
                    pass
            if ok and maximize is True:
                u.ShowWindow(hwnd, SW_MAXIMIZE)
            return ok

        # ---------------------------------------------------------- 화면 캡처
        def capture_thumb(self, x: int, y: int, radius: int = 70) -> str | None:
            try:
                from PIL import ImageGrab

                left = max(0, int(x) - radius)
                top = max(0, int(y) - radius)
                right = int(x) + radius
                bottom = int(y) + radius
                image = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)
                image.thumbnail((200, 160))
                buffer = io.BytesIO()
                image.save(buffer, format="PNG", optimize=True)
                return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
            except Exception as exc:  # noqa: BLE001 - 썸네일 실패는 좌표 저장을 막지 않는다
                LOG.debug("thumb capture failed: %s", exc)
                return None

        def beep(self) -> None:
            try:
                self.user32.MessageBeep(0x40)
            except Exception:  # noqa: BLE001
                pass

        def continue_dialog(self, message: str, title: str) -> bool:
            """모든 창 위에 뜨는 확인 팝업. [확인]을 누를 때까지 기다린다."""
            MB_OK = 0x00000000
            MB_ICONINFORMATION = 0x00000040
            MB_TOPMOST = 0x00040000
            MB_SETFOREGROUND = 0x00010000
            try:
                self.user32.MessageBoxW(
                    None, str(message), str(title), MB_OK | MB_ICONINFORMATION | MB_TOPMOST | MB_SETFOREGROUND
                )
                return True
            except Exception as exc:  # noqa: BLE001
                LOG.warning("continue dialog failed: %s", exc)
                return False

        def close_continue_dialog(self, title: str) -> None:
            try:
                hwnd = self.user32.FindWindowW("#32770", str(title))
                if hwnd:
                    self.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
            except Exception:  # noqa: BLE001
                pass

        # ---------------------------------------------------------- 실행
        def _window_snapshot(self) -> list[dict[str, Any]]:
            """주소 열기 전후를 비교할 창 목록(앞 창·Z 순서 포함). 못 읽으면 빈 목록."""
            try:
                return self.list_windows()
            except Exception as exc:  # noqa: BLE001 - 목록 실패는 포커스만 건너뛴다
                LOG.debug("window snapshot failed: %s", exc)
                return []

        def _focus_opened_window(
            self, process: str, url: str, before: list[dict[str, Any]]
        ) -> dict[str, Any]:
            """방금 연 브라우저 창을 앞으로 가져온다(최소화면 복원)."""
            return chrome_profiles.focus_after_open(
                str(process or ""),
                str(url or ""),
                before,
                snapshot=self._window_snapshot,
                activate=lambda hwnd, _item: self._activate_hwnd(int(hwnd), maximize=None),
            )

        def open_url(
            self, url: str, browser: str = "auto", profile: str = "", profile_name: str = ""
        ) -> dict[str, Any]:
            self._require()
            target = str(url or "").strip()
            if not target.lower().startswith(("http://", "https://", "file://")):
                raise RuntimeError("열 주소가 http/https 가 아닙니다: " + (target or "(비어 있음)"))
            picked = str(browser or "auto").strip().lower()
            # 열기 전 창 목록을 먼저 잡아 둔다 — 새로 생긴 창이나 앞으로 올라온 창을 가려낸다.
            before = self._window_snapshot()
            if picked not in ("", "auto"):
                # 고른 크롬/엣지 프로필 창에 새 탭으로 열고, 그 창을 앞으로 가져온다.
                return chrome_profiles.open_url(
                    target,
                    picked,
                    profile,
                    profile_name,
                    focus=lambda process, opened: self._focus_opened_window(process, opened, before),
                )
            try:
                os.startfile(target)  # type: ignore[attr-defined]
            except Exception:
                webbrowser.open(target)
            focused = self._focus_opened_window("", target, before)
            message = "기본 브라우저에 새 탭으로 열었습니다."
            if focused.get("ok"):
                message += " 창을 앞으로 가져왔습니다."
            elif focused.get("message"):
                message += " " + str(focused["message"])
            return {"ok": True, "browser": "auto", "focus": focused, "message": message}

        def launch_app(self, path: str, args: str = "", cwd: str = "", wait: bool = False, wait_seconds: int = 20) -> dict[str, Any]:
            target = str(path or "").strip().strip('"')
            if not target:
                raise RuntimeError("실행할 프로그램 경로가 비어 있습니다.")
            resolved = Path(os.path.expandvars(target)).expanduser()
            if not resolved.exists():
                raise RuntimeError(f"프로그램을 찾지 못했습니다: {target}")
            argument_list = shlex.split(args, posix=False) if args else []
            workdir = str(Path(cwd).expanduser()) if cwd else None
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
                time.sleep(0.4)
            return {"ok": True, "pid": process.pid, "message": message}

else:  # pragma: no cover - 개발/테스트 환경

    class WindowsBackend(Backend):  # type: ignore[no-redef]
        name = "unavailable"
        platform = "windows"

        def _fail(self) -> RuntimeError:
            return RuntimeError(
                "화면 클릭·키보드 입력·창 제어는 Windows PC 에서만 동작합니다. "
                "지금은 " + sys.platform + " 환경입니다."
            )

        def pointer_position(self) -> dict[str, Any]:
            return {"ok": False, "x": None, "y": None, "message": str(self._fail())}

        def screen_click(self, x: int, y: int, button: str = "left") -> dict[str, Any]:
            raise self._fail()

        def scroll(self, delta: int = -360, x: int | None = None, y: int | None = None) -> dict[str, Any]:
            raise self._fail()

        def type_text(self, text: str, interval_ms: int = 12) -> dict[str, Any]:
            raise self._fail()

        def paste_text(self, text: str) -> dict[str, Any]:
            raise self._fail()

        def press_keys(self, keys: str) -> dict[str, Any]:
            raise self._fail()

        def launch_app(self, path: str, args: str = "", cwd: str = "", wait: bool = False, wait_seconds: int = 20) -> dict[str, Any]:
            raise self._fail()

        def open_url(
            self, url: str, browser: str = "auto", profile: str = "", profile_name: str = ""
        ) -> dict[str, Any]:
            target = str(url or "").strip()
            if not target.lower().startswith(("http://", "https://", "file://")):
                raise RuntimeError("열 주소가 http/https 가 아닙니다: " + (target or "(비어 있음)"))
            if not webbrowser.open(target):
                raise RuntimeError("브라우저를 열지 못했습니다.")
            return {"ok": True, "browser": "auto", "message": "기본 브라우저로 열었습니다."}

        def focus_window(self, query: str, maximize: bool = True) -> dict[str, Any]:
            raise self._fail()


class NullBackend(Backend):
    """Windows 가 아닐 때 쓰는 안내용 백엔드."""

    name = "null"

    def pointer_position(self) -> dict[str, Any]:
        return {"ok": False, "x": None, "y": None, "message": "마우스 위치는 Windows PC 에서만 읽을 수 있습니다."}

    def screen_click(self, x: int, y: int, button: str = "left") -> dict[str, Any]:
        raise RuntimeError("화면 클릭은 Windows PC 에서만 동작합니다.")

    def scroll(self, delta: int = -360, x: int | None = None, y: int | None = None) -> dict[str, Any]:
        raise RuntimeError("마우스 스크롤은 Windows PC 에서만 동작합니다.")

    def type_text(self, text: str, interval_ms: int = 12) -> dict[str, Any]:
        raise RuntimeError("키보드 입력은 Windows PC 에서만 동작합니다.")

    def paste_text(self, text: str) -> dict[str, Any]:
        raise RuntimeError("키보드 입력은 Windows PC 에서만 동작합니다.")

    def press_keys(self, keys: str) -> dict[str, Any]:
        raise RuntimeError("키보드 입력은 Windows PC 에서만 동작합니다.")

    def open_url(
        self, url: str, browser: str = "auto", profile: str = "", profile_name: str = ""
    ) -> dict[str, Any]:
        raise RuntimeError("주소 열기는 Windows PC 에서만 동작합니다.")

    def focus_window(self, query: str, maximize: bool = True) -> dict[str, Any]:
        raise RuntimeError("창 제어는 Windows PC 에서만 동작합니다.")


_BACKEND: Backend | None = None


def backend() -> Backend:
    global _BACKEND
    if _BACKEND is None:
        _BACKEND = WindowsBackend() if IS_WINDOWS else NullBackend()
    return _BACKEND


def set_backend(value: Backend | None) -> None:
    """테스트에서 가짜 백엔드를 끼울 때 쓴다."""
    global _BACKEND
    _BACKEND = value


def default_download_name(url: str) -> str:
    name = os.path.basename(str(url).split("?")[0].rstrip("/")) or "download"
    return name
