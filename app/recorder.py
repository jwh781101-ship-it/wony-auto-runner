"""전체 작업 녹화 — 마우스·키보드로 한 일을 자동화 단계로 바꾼다.

두 부분으로 나뉜다.

* `EventCompiler` — 플랫폼 독립. 들어온 클릭·글자·특수키를 v3 단계
  (`open_url`, `screen_click`, `type_text`, `key_press`, `wait`) 로 바꾼다.
  Windows 없이도 단위 테스트할 수 있다.
* `WindowsInputHook` — Windows 전용. 표준 라이브러리 `ctypes` 로
  `SetWindowsHookExW(WH_MOUSE_LL / WH_KEYBOARD_LL)` 전역 훅을 별도 스레드에
  걸고, `GetMessageW` 루프에서 실제 입력을 모아 `EventCompiler` 에 넘긴다.
  Pillow·pystray 외에 새 패키지는 쓰지 않는다(tkinter 는 exe 에서 제외돼 있다).

녹화를 끝내는 단축키는 `F9` 이고, 자기 창(WonyAutoRunner 대시보드)에서 한
클릭은 단계로 남기지 않는다.
"""

from __future__ import annotations

import ctypes
import threading
import time
from typing import Any, Callable

from .paths import IS_WINDOWS
from .util import LOG, iso

# ---------------------------------------------------------------- 컴파일 규칙
MIN_GAP_MS = 1200          # 이보다 오래 멈췄으면 [기다리기] 를 넣는다
WAIT_UNIT_MS = 500         # 500ms 단위로 반올림
MAX_WAIT_MS = 15000        # 한 번에 기다린 시간은 최대 15초까지만
DOUBLE_MS = 500            # 직전 클릭과 이 시간 안이면
DOUBLE_PX = 5              # 이 거리 안이면 더블클릭으로 합친다
MAX_STEPS = 400            # 안전 장치 — 너무 길어지면 더 기록하지 않는다

OWN_WINDOW_MARK = "WonyAutoRunner"
TERMINATE_KEYS = ("F9",)

#: 특수키 — 글자 대신 `key_press` 단계로 남긴다. (엔진이 아는 이름)
SPECIAL_KEYS = {
    0x0D: "Enter",
    0x09: "Tab",
    0x1B: "Escape",
    0x08: "Backspace",
    0x2E: "Delete",
    0x2D: "Insert",
    0x24: "Home",
    0x23: "End",
    0x21: "PageUp",
    0x22: "PageDown",
    0x25: "Left",
    0x26: "Up",
    0x27: "Right",
    0x28: "Down",
    0x14: "CapsLock",
    0x2C: "PrintScreen",
    0x5B: "Win",
    0x5C: "Win",
}

MODIFIER_VKS = {
    0x10, 0xA0, 0xA1,  # Shift
    0x11, 0xA2, 0xA3,  # Ctrl
    0x12, 0xA4, 0xA5,  # Alt
    0x5B, 0x5C,        # Win
}
CTRL_VKS = (0x11, 0xA2, 0xA3)
ALT_VKS = (0x12, 0xA4, 0xA5)
SHIFT_VKS = (0x10, 0xA0, 0xA1)


def key_name(vk: int) -> str:
    """가상 키 코드 → 엔진이 아는 키 이름."""
    if vk in SPECIAL_KEYS:
        return SPECIAL_KEYS[vk]
    if 0x70 <= vk <= 0x87:  # F1 ~ F24
        return f"F{vk - 0x6F}"
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:  # 0-9 / A-Z
        return chr(vk)
    return ""


def window_label(title: str) -> str:
    """창 제목에서 짧은 이름만 — 예: '네이버 - Chrome' → 'Chrome'."""
    text = " ".join(str(title or "").split())
    if not text:
        return ""
    for separator in (" - ", " — ", " | "):
        if separator in text:
            tail = text.split(separator)[-1].strip()
            text = tail or text
            break
    return text[:24]


def is_own_window(title: str) -> bool:
    return OWN_WINDOW_MARK.lower() in str(title or "").lower()


class EventCompiler:
    """녹화된 원시 입력 → v3 단계 목록."""

    def __init__(
        self,
        url: str = "",
        browser: str = "auto",
        profile: str = "",
        profile_name: str = "",
        record_waits: bool = True,
        terminate_keys: tuple[str, ...] = TERMINATE_KEYS,
    ) -> None:
        self.record_waits = bool(record_waits)
        self.terminate_keys = tuple(terminate_keys or TERMINATE_KEYS)
        self.steps: list[dict[str, Any]] = []
        self.finished = False
        self.overflow = False
        self._pending: list[str] = []
        self._pending_scroll: dict[str, Any] | None = None
        self._last_scroll_at: float | None = None
        self._last_char_at: float | None = None
        self._last_at: float | None = None
        self._last_click: tuple[int, int, float, int] | None = None
        if url:
            self.steps.append(
                {
                    "type": "open_url",
                    "url": str(url),
                    "browser": browser or "auto",
                    "profile": profile if (browser or "auto") != "auto" else "",
                    "profileName": profile_name or "",
                    "description": "",
                    "enabled": True,
                }
            )

    # ------------------------------------------------------------------ 시간
    def begin(self, at: float | None = None) -> None:
        """녹화 시작 시각. 첫 동작까지 걸린 시간도 [기다리기] 로 남길 수 있게 한다."""
        self._last_at = time.time() if at is None else float(at)

    @staticmethod
    def _now(at: float | None) -> float:
        return time.time() if at is None else float(at)

    @property
    def step_count(self) -> int:
        return len(self.steps) + (1 if self._pending else 0) + (1 if self._pending_scroll else 0)

    def snapshot(self) -> list[dict[str, Any]]:
        """지금까지의 단계(아직 묶이는 중인 글자·스크롤 포함) — 실시간 미리보기용."""
        steps = list(self.steps)
        if self._pending_scroll:
            steps.append(self._make_scroll_step(self._pending_scroll))
        if self._pending:
            steps.append(
                {
                    "type": "type_text",
                    "text": "".join(self._pending),
                    "method": "paste",
                    "description": "",
                    "enabled": True,
                }
            )
        return steps

    # ------------------------------------------------------------------ 기록
    def click(
        self,
        x: int,
        y: int,
        button: str = "left",
        window_title: str = "",
        at: float | None = None,
    ) -> bool:
        """마우스 클릭 한 번. 기록했으면 True."""
        if self.finished:
            return False
        if is_own_window(window_title):  # 대시보드·[녹화 끝내기] 버튼 클릭은 무시
            return False
        moment = self._now(at)
        mode = (button or "left").strip().lower()
        if mode not in ("left", "right", "double"):
            mode = "left"
        self.flush_scroll(at=self._last_scroll_at)
        self.flush(at=self._last_char_at if self._last_char_at is not None else moment)

        # 짧은 간격·같은 자리 두 번째 클릭은 더블클릭으로 합친다.
        if mode == "left" and self._last_click is not None:
            px, py, pat, index = self._last_click
            if (
                (moment - pat) * 1000.0 <= DOUBLE_MS
                and abs(int(x) - px) <= DOUBLE_PX
                and abs(int(y) - py) <= DOUBLE_PX
                and index < len(self.steps)
            ):
                self.steps[index]["button"] = "double"
                self._last_click = None
                self._last_at = moment
                return True

        self._maybe_wait(moment)
        label = window_label(window_title)
        description = f"{label}에서 ({int(x)}, {int(y)}) 클릭" if label else ""
        index = self._push(
            {
                "type": "screen_click",
                "x": int(x),
                "y": int(y),
                "button": mode,
                "description": description,
                "enabled": True,
            }
        )
        self._last_at = moment
        self._last_click = (int(x), int(y), moment, index) if mode == "left" else None
        return True

    def char(self, text: str, at: float | None = None) -> bool:
        """글자 하나(또는 조합된 한 덩어리). 연속된 글자는 하나의 입력 단계로 묶는다."""
        if self.finished or not text:
            return False
        moment = self._now(at)
        self.flush_scroll(at=self._last_scroll_at)
        if self._pending and self._last_char_at is not None:
            gap_ms = (moment - self._last_char_at) * 1000.0
            if gap_ms >= MIN_GAP_MS:  # 오래 멈췄으면 앞 묶음을 끊는다
                self.flush(at=self._last_char_at)
        if not self._pending:
            self._maybe_wait(moment)
        self._pending.append(str(text))
        self._last_char_at = moment
        self._last_at = moment
        return True

    def key(self, name: str, at: float | None = None) -> str:
        """특수키/조합키. 'finished' 면 녹화를 끝낸다(F9)."""
        if self.finished:
            return "ignored"
        text = str(name or "").strip()
        if not text:
            return "ignored"
        if text.upper() in self.terminate_keys:
            self.finished = True
            return "finished"
        moment = self._now(at)
        self.flush_scroll(at=self._last_scroll_at)
        self.flush(at=self._last_char_at if self._last_char_at is not None else moment)
        self._maybe_wait(moment)
        self._push({"type": "key_press", "keys": text, "description": "", "enabled": True})
        self._last_at = moment
        self._last_click = None
        return "recorded"

    def finish(self, at: float | None = None) -> list[dict[str, Any]]:
        """녹화 종료 — 묶이던 글자를 마저 넣고 단계 목록을 돌려준다."""
        self.finished = True
        self.flush_scroll(at=self._last_scroll_at)
        self.flush(at=self._last_char_at if self._last_char_at is not None else self._now(at))
        return list(self.steps)

    def scroll(
        self,
        delta: int,
        x: int = 0,
        y: int = 0,
        window_title: str = "",
        at: float | None = None,
    ) -> bool:
        """마우스 휠 스크롤. 연속된 휠은 하나의 스크롤 단계로 묶는다."""
        if self.finished or not delta:
            return False
        if is_own_window(window_title):
            return False
        moment = self._now(at)
        self.flush(at=self._last_char_at if self._last_char_at is not None else moment)

        direction = "up" if delta > 0 else "down"
        if (
            self._pending_scroll
            and self._pending_scroll.get("direction") == direction
            and self._last_scroll_at is not None
            and (moment - self._last_scroll_at) * 1000.0 <= 1000.0
        ):
            self._pending_scroll["delta"] += int(delta)
            self._last_scroll_at = moment
            self._last_at = moment
            return True

        self.flush_scroll(at=self._last_scroll_at)
        self._maybe_wait(moment)
        self._pending_scroll = {
            "direction": direction,
            "delta": int(delta),
            "x": int(x or 0),
            "y": int(y or 0),
            "window": str(window_title or ""),
        }
        self._last_scroll_at = moment
        self._last_at = moment
        self._last_click = None
        return True

    def flush_scroll(self, at: float | None = None) -> None:
        if not self._pending_scroll:
            return
        step = self._make_scroll_step(self._pending_scroll)
        self._pending_scroll = None
        self._push(step)
        if at is not None:
            self._last_at = float(at)
        self._last_scroll_at = None
        self._last_click = None

    def _make_scroll_step(self, item: dict[str, Any]) -> dict[str, Any]:
        delta = int(item.get("delta") or -360)
        direction = "위로" if delta > 0 else "아래로"
        notches = max(1, round(abs(delta) / 120))
        label = window_label(item.get("window", ""))
        desc = f"{label}에서 {direction} {notches}칸 스크롤" if label else f"{direction} {notches}칸 스크롤"
        return {
            "type": "mouse_scroll",
            "x": int(item.get("x") or 0),
            "y": int(item.get("y") or 0),
            "delta": delta,
            "clicks": delta // 120,
            "description": desc,
            "enabled": True,
        }

    def flush(self, at: float | None = None) -> None:
        if not self._pending:
            return
        text = "".join(self._pending)
        self._pending = []
        self._push({"type": "type_text", "text": text, "method": "paste", "description": "", "enabled": True})
        if at is not None:
            self._last_at = float(at)
        self._last_char_at = None
        self._last_click = None

    # ------------------------------------------------------------------ 내부
    def _push(self, step: dict[str, Any]) -> int:
        if len(self.steps) >= MAX_STEPS:
            self.overflow = True
            return len(self.steps) - 1
        self.steps.append(step)
        return len(self.steps) - 1

    def _maybe_wait(self, at: float) -> None:
        if not self.record_waits or self._last_at is None:
            return
        gap_ms = (at - self._last_at) * 1000.0
        if gap_ms < MIN_GAP_MS:
            return
        ms = int(round(gap_ms / float(WAIT_UNIT_MS))) * WAIT_UNIT_MS
        ms = max(WAIT_UNIT_MS, min(MAX_WAIT_MS, ms))
        self._push({"type": "wait", "ms": ms, "description": "", "enabled": True})


# ---------------------------------------------------------------- Windows 훅
WM_QUIT = 0x0012
WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MOUSEWHEEL = 0x020A
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105

LLMHF_INJECTED = 0x00000001
LLKHF_INJECTED = 0x00000010
GA_ROOT = 2

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_CAPITAL = 0x14
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", _POINT),
        ("mouseData", ctypes.c_ulong),
        ("flags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", ctypes.c_ulong),
        ("scanCode", ctypes.c_ulong),
        ("flags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class WindowsInputHook:
    """전역 마우스·키보드 후킹 (Windows 전용, ctypes 표준 라이브러리만 사용)."""

    def __init__(self, compiler: EventCompiler, on_finish: Callable[[str], None] | None = None) -> None:
        self.compiler = compiler
        self.on_finish = on_finish
        self.thread: threading.Thread | None = None
        self.thread_id = 0
        self.ready = threading.Event()
        self.stopped = threading.Event()
        self.error = ""
        self._user32: Any = None
        self._mouse_hook: Any = None
        self._key_hook: Any = None
        self._mouse_proc: Any = None
        self._key_proc: Any = None
        self._pressed: set[int] = set()
        self._finishing = False

    # ------------------------------------------------------------------ 수명
    def start(self) -> bool:
        if not IS_WINDOWS:  # pragma: no cover - 테스트 보호
            raise RuntimeError("녹화는 Windows PC 에서만 동작합니다.")
        self.thread = threading.Thread(target=self._run, name="wony-record-hook", daemon=True)
        self.thread.start()
        self.ready.wait(4.0)
        if self.error:
            raise RuntimeError(self.error)
        if not self.ready.is_set():
            raise RuntimeError("녹화 준비가 시간 안에 끝나지 않았습니다. 다시 시도해 주세요.")
        return True

    def stop(self) -> None:
        if self.thread is None:
            return
        try:
            if self.thread_id:
                self._user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)
        except Exception as exc:  # noqa: BLE001
            LOG.debug("hook quit post failed: %s", exc)
        if threading.current_thread() is not self.thread:
            self.thread.join(2.5)

    # ------------------------------------------------------------------ 스레드
    def _run(self) -> None:  # pragma: no cover - Windows 전용
        from ctypes import wintypes

        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            self._user32 = user32
            hook_proc = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

            user32.SetWindowsHookExW.argtypes = [ctypes.c_int, hook_proc, wintypes.HINSTANCE, wintypes.DWORD]
            user32.SetWindowsHookExW.restype = ctypes.c_void_p
            user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
            user32.CallNextHookEx.restype = ctypes.c_ssize_t
            user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
            user32.UnhookWindowsHookEx.restype = wintypes.BOOL
            user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
            user32.GetMessageW.restype = ctypes.c_int
            user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
            user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
            user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.PostThreadMessageW.restype = wintypes.BOOL
            user32.WindowFromPoint.argtypes = [_POINT]
            user32.WindowFromPoint.restype = wintypes.HWND
            user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
            user32.GetAncestor.restype = wintypes.HWND
            user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
            user32.GetWindowTextLengthW.restype = ctypes.c_int
            user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
            user32.GetWindowTextW.restype = ctypes.c_int
            user32.GetForegroundWindow.restype = wintypes.HWND
            user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
            user32.GetWindowThreadProcessId.restype = wintypes.DWORD
            user32.GetKeyboardLayout.argtypes = [wintypes.DWORD]
            user32.GetKeyboardLayout.restype = ctypes.c_void_p
            user32.GetKeyboardState.argtypes = [ctypes.POINTER(ctypes.c_ubyte)]
            user32.GetKeyboardState.restype = wintypes.BOOL
            user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
            user32.GetAsyncKeyState.restype = ctypes.c_short
            user32.GetKeyState.argtypes = [ctypes.c_int]
            user32.GetKeyState.restype = ctypes.c_short
            user32.ToUnicodeEx.argtypes = [
                wintypes.UINT,
                wintypes.UINT,
                ctypes.POINTER(ctypes.c_ubyte),
                wintypes.LPWSTR,
                ctypes.c_int,
                wintypes.UINT,
                ctypes.c_void_p,
            ]
            user32.ToUnicodeEx.restype = ctypes.c_int
            kernel32.GetCurrentThreadId.restype = wintypes.DWORD

            self._mouse_proc = hook_proc(self._on_mouse)
            self._key_proc = hook_proc(self._on_key)
            self.thread_id = int(kernel32.GetCurrentThreadId())
            self._mouse_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mouse_proc, None, 0)
            self._key_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._key_proc, None, 0)
            if not self._mouse_hook or not self._key_hook:
                self.error = (
                    "녹화 장치를 설치하지 못했습니다(오류 "
                    f"{ctypes.get_last_error()}). 보안 프로그램이 후킹을 막고 있는지 확인해 주세요."
                )
                return
        except Exception as exc:  # noqa: BLE001
            self.error = f"녹화 장치를 준비하지 못했습니다: {exc}"
            LOG.exception("record hook setup failed")
            return
        finally:
            self.ready.set()

        try:
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:  # noqa: BLE001
            LOG.warning("record hook loop failed: %s", exc)
        finally:
            for hook in (self._mouse_hook, self._key_hook):
                if hook:
                    try:
                        user32.UnhookWindowsHookEx(hook)
                    except Exception:  # noqa: BLE001
                        pass
            self._mouse_hook = None
            self._key_hook = None
            self.stopped.set()
            LOG.debug("record hook stopped")

    # ------------------------------------------------------------------ 콜백
    def _next(self, n_code: int, w_param: int, l_param: int) -> int:  # pragma: no cover - Windows 전용
        try:
            return int(self._user32.CallNextHookEx(None, n_code, w_param, l_param))
        except Exception:  # noqa: BLE001
            return 0

    def _on_mouse(self, n_code: int, w_param: int, l_param: int) -> int:  # pragma: no cover - Windows 전용
        try:
            if n_code >= 0:
                info = ctypes.cast(l_param, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents
                injected = bool(int(info.flags) & LLMHF_INJECTED)
                if not injected:
                    x, y = int(info.pt.x), int(info.pt.y)
                    if w_param in (WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_LBUTTONDBLCLK):
                        button = "right" if w_param == WM_RBUTTONDOWN else "left"
                        self.compiler.click(x, y, button, self._window_title_at(x, y))
                    elif w_param == WM_MOUSEWHEEL:
                        raw = (int(info.mouseData) >> 16) & 0xFFFF
                        delta = ctypes.c_short(raw).value
                        if delta != 0:
                            self.compiler.scroll(delta, x, y, self._window_title_at(x, y))
        except Exception as exc:  # noqa: BLE001 - 훅 안에서는 조용히 넘어간다
            LOG.debug("record mouse hook error: %s", exc)
        return self._next(n_code, w_param, l_param)

    def _on_key(self, n_code: int, w_param: int, l_param: int) -> int:  # pragma: no cover - Windows 전용
        try:
            if n_code >= 0:
                info = ctypes.cast(l_param, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
                injected = bool(int(info.flags) & LLKHF_INJECTED)
                vk = int(info.vkCode)
                scan = int(info.scanCode)
                if w_param in (WM_KEYUP, WM_SYSKEYUP):
                    self._pressed.discard(vk)
                elif w_param in (WM_KEYDOWN, WM_SYSKEYDOWN) and not injected:
                    self._handle_key(vk, scan)
        except Exception as exc:  # noqa: BLE001
            LOG.debug("record key hook error: %s", exc)
        return self._next(n_code, w_param, l_param)

    def _handle_key(self, vk: int, scan: int) -> None:  # pragma: no cover - Windows 전용
        if vk in self._pressed:  # 키를 누르고 있을 때 반복은 한 번만
            return
        self._pressed.add(vk)

        name = key_name(vk)
        if name.upper() in self.compiler.terminate_keys:
            if self.compiler.key(name) == "finished":
                self._finish("F9")
            return

        if vk in MODIFIER_VKS:
            return

        ctrl = any(self._down(code) for code in CTRL_VKS)
        alt = any(self._down(code) for code in ALT_VKS)
        shift = any(self._down(code) for code in SHIFT_VKS)
        foreground = self._window_title(self._user32.GetForegroundWindow())
        if is_own_window(foreground):  # 대시보드에서 누른 키는 기록하지 않는다
            return

        combo = ""
        if ctrl or alt:
            parts: list[str] = []
            if ctrl:
                parts.append("Ctrl")
            if alt:
                parts.append("Alt")
            if shift:
                parts.append("Shift")
            base = name or (chr(vk) if 0x30 <= vk <= 0x5A else "")
            if base:
                combo = "+".join(parts + [base])
        if combo:
            self.compiler.key(combo)
            return
        if name and (vk in SPECIAL_KEYS or 0x70 <= vk <= 0x87):
            self.compiler.key(name)
            return

        text = self._to_text(vk, scan)
        if text:
            printable = "".join(ch for ch in text if ch.isprintable())
            if printable:
                self.compiler.char(printable)
                return
        if name:  # ToUnicodeEx 가 비어 있어도 이름을 아는 키는 남긴다
            self.compiler.key(name)

    def _finish(self, reason: str) -> None:  # pragma: no cover - Windows 전용
        if self._finishing:
            return
        self._finishing = True
        callback = self.on_finish
        if callback is None:
            return
        threading.Thread(target=lambda: callback(reason), name="wony-record-finish", daemon=True).start()

    def _down(self, vk: int) -> bool:  # pragma: no cover - Windows 전용
        try:
            return bool(self._user32.GetAsyncKeyState(vk) & 0x8000)
        except Exception:  # noqa: BLE001
            return False

    def _window_title(self, hwnd: Any) -> str:  # pragma: no cover - Windows 전용
        try:
            handle = int(hwnd or 0)
            if not handle:
                return ""
            length = int(self._user32.GetWindowTextLengthW(handle))
            if length <= 0:
                return ""
            buffer = ctypes.create_unicode_buffer(length + 1)
            self._user32.GetWindowTextW(handle, buffer, length + 1)
            return buffer.value
        except Exception:  # noqa: BLE001
            return ""

    def _window_title_at(self, x: int, y: int) -> str:  # pragma: no cover - Windows 전용
        try:
            handle = self._user32.WindowFromPoint(_POINT(int(x), int(y)))
            root = self._user32.GetAncestor(handle, GA_ROOT) if handle else None
            return self._window_title(root or handle)
        except Exception:  # noqa: BLE001
            return ""

    def _to_text(self, vk: int, scan: int) -> str:  # pragma: no cover - Windows 전용
        try:
            state = (ctypes.c_ubyte * 256)()
            self._user32.GetKeyboardState(state)
            shift_down = any(self._down(code) for code in SHIFT_VKS)
            state[VK_SHIFT] = 0x80 if shift_down else 0
            caps = bool(int(self._user32.GetKeyState(VK_CAPITAL)) & 0x0001)
            state[VK_CAPITAL] = 0x01 if caps else 0
            buffer = ctypes.create_unicode_buffer(8)
            thread_id = int(self._user32.GetWindowThreadProcessId(self._user32.GetForegroundWindow(), None))
            layout = self._user32.GetKeyboardLayout(thread_id) if thread_id else self._user32.GetKeyboardLayout(0)
            # 1 << 2 = 데드키 상태를 바꾸지 않는다.
            count = int(self._user32.ToUnicodeEx(vk, scan, state, buffer, 8, 1 << 2, layout))
            if count <= 0:
                return ""
            return buffer.value[:count]
        except Exception:  # noqa: BLE001
            return ""


# ---------------------------------------------------------------- 녹화 컨트롤
def default_hook_factory() -> Callable[[EventCompiler, Callable[[str], None]], Any] | None:
    """Windows 면 훅을, 아니면 None(안내 문구용)."""
    if not IS_WINDOWS:
        return None
    return lambda compiler, on_finish: WindowsInputHook(compiler, on_finish)


class Recorder:
    """대시보드 하나에 붙는 녹화 상태 — 시작·중지·상태 조회."""

    def __init__(self, backend: Any = None, hook_factory: Callable[..., Any] | None = None) -> None:
        self.backend = backend
        self.hook_factory = hook_factory
        self.lock = threading.RLock()
        self.compiler: EventCompiler | None = None
        self.hook: Any = None
        self.active = False
        self.starting = False
        self.append = False
        self.url = ""
        self.session = 0
        self.started_at = 0.0
        self.stopped_at = 0.0
        self.reason = ""
        self.message = ""
        self.finished = False
        self.last_steps: list[dict[str, Any]] = []

    # ------------------------------------------------------------------ 시작
    def start(
        self,
        url: str = "",
        browser: str = "auto",
        profile: str = "",
        profile_name: str = "",
        record_waits: bool = True,
        append: bool = False,
    ) -> dict[str, Any]:
        with self.lock:
            if self.active:
                payload = self._status()
                payload.update(
                    {"ok": False, "message": "이미 녹화 중입니다. 먼저 [⏹️ 녹화 끝내기]를 눌러 주세요."}
                )
                return payload
            factory = self.hook_factory if self.hook_factory is not None else default_hook_factory()
            if factory is None:
                payload = self._status()
                payload.update(
                    {
                        "ok": False,
                        "supported": False,
                        "message": "녹화는 Windows PC 에서만 동작합니다. Windows 에서 WonyAutoRunner.exe 로 실행해 주세요.",
                    }
                )
                return payload
            if self.starting:
                payload = self._status()
                payload.update({"ok": False, "message": "녹화를 준비하는 중입니다. 잠시만 기다려 주세요."})
                return payload
            self.starting = True

        # 훅 설치·주소 열기는 몇 초 걸릴 수 있으므로 잠금 밖에서 한다
        # (대시보드의 2초 폴링이 멈추지 않게).
        target = str(url or "").strip()
        compiler = EventCompiler(
            url=target,
            browser=browser or "auto",
            profile=profile,
            profile_name=profile_name,
            record_waits=record_waits,
        )
        compiler.begin()
        try:
            hook = factory(compiler, self._on_hook_finish)
            hook.start()
        except Exception as exc:  # noqa: BLE001
            LOG.warning("record start failed: %s", exc)
            with self.lock:
                self.starting = False
                payload = self._status()
            payload.update({"ok": False, "message": f"녹화를 시작하지 못했습니다: {exc}"})
            return payload
        with self.lock:
            self.starting = False
            self.compiler = compiler
            self.hook = hook
            self.active = True
            self.append = bool(append)
            self.url = target
            self.session += 1
            self.started_at = time.time()
            self.stopped_at = 0.0
            self.reason = ""
            self.message = ""
            self.finished = False
            self.last_steps = []
        self._beep()
        opened = ""
        if target:
            opened = self._open_url(target, browser or "auto", profile, profile_name)
        LOG.info("recording started (session=%s, url=%s)", self.session, target or "-")
        payload = self.status()
        payload.update({"ok": True, "session": self.session, "opened": opened})
        return payload

    # ------------------------------------------------------------------ 중지
    def stop(self, reason: str = "manual") -> dict[str, Any]:
        with self.lock:
            if not self.active:
                payload = self._status()
                payload.update({"ok": False, "message": "지금은 녹화 중이 아닙니다."})
                return payload
            self.active = False
            compiler = self.compiler
            hook = self.hook
        try:
            if hook is not None:
                hook.stop()
        except Exception as exc:  # noqa: BLE001
            LOG.debug("hook stop failed: %s", exc)
        steps = compiler.finish() if compiler is not None else []
        with self.lock:
            self.hook = None
            self.last_steps = steps
            self.stopped_at = time.time()
            self.reason = reason or "manual"
            self.finished = True
            if compiler is not None and compiler.overflow:
                self.message = f"동작이 너무 많아 {MAX_STEPS}개까지만 기록했습니다."
            self._beep()
            LOG.info("recording stopped (session=%s, %s steps, %s)", self.session, len(steps), self.reason)
            payload = self._status()
            payload.update({"ok": True, "steps": steps, "stepCount": len(steps), "session": self.session})
            return payload

    # ------------------------------------------------------------------ 상태
    def status(self) -> dict[str, Any]:
        with self.lock:
            return self._status()

    def _status(self) -> dict[str, Any]:
        compiler = self.compiler
        if self.active and compiler is not None:
            steps = compiler.snapshot()
        else:
            steps = list(self.last_steps)
        supported = self.hook_factory is not None or default_hook_factory() is not None
        return {
            "ok": True,
            "supported": bool(supported),
            "active": self.active,
            "session": self.session,
            "append": self.append,
            "url": self.url,
            "recordWaits": bool(compiler.record_waits) if compiler is not None else False,
            "stepCount": len(steps),
            "steps": steps,
            "startedAt": self._iso(self.started_at),
            "stoppedAt": self._iso(self.stopped_at),
            "finished": self.finished,
            "reason": self.reason,
            "message": self.message,
        }

    @staticmethod
    def _iso(moment: float) -> str:
        if not moment:
            return ""
        from datetime import datetime

        return iso(datetime.fromtimestamp(moment))

    # ------------------------------------------------------------------ 내부
    def _on_hook_finish(self, reason: str = "F9") -> None:
        """F9 로 끝났을 때 — 훅 스레드가 아니라 새 스레드에서 정리한다."""
        threading.Thread(target=lambda: self.stop(reason or "F9"), name="wony-record-stop", daemon=True).start()

    def _open_url(self, url: str, browser: str, profile: str, profile_name: str) -> str:
        backend = self.backend
        if backend is None:
            self.message = "브라우저를 열 수 없어 녹화만 시작했습니다."
            return ""
        try:
            result = backend.open_url(url, browser, profile, profile_name)
            return str(result.get("message") or "")
        except Exception as exc:  # noqa: BLE001 - 주소 열기 실패는 녹화를 막지 않는다
            LOG.warning("record open_url failed: %s", exc)
            self.message = f"시작 주소를 열지 못했습니다: {exc}"
            return self.message

    def _beep(self) -> None:
        try:
            if self.backend is not None:
                self.backend.beep()
        except Exception:  # noqa: BLE001
            pass
