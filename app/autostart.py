"""Windows 시작 시 자동 실행 (HKCU\\...\\Run)."""

from __future__ import annotations

import os
import sys

from .paths import IS_WINDOWS
from .util import LOG

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "WonyAutoRunner"


def command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    main_py = os.path.join(root, "main.py")
    return f'"{sys.executable}" "{main_py}"'


def is_enabled() -> bool:
    if not IS_WINDOWS:
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, VALUE_NAME)
            return bool(str(value).strip())
    except OSError:
        return False
    except Exception:  # noqa: BLE001
        LOG.debug("autostart read failed", exc_info=True)
        return False


def set_enabled(flag: bool) -> tuple[bool, str]:
    if not IS_WINDOWS:
        return False, "Windows에서만 사용할 수 있는 기능입니다."
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE) as key:
            if flag:
                winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, command())
            else:
                try:
                    winreg.DeleteValue(key, VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True, "Windows 시작 시 자동 실행을 설정했습니다." if flag else "자동 실행을 해제했습니다."
    except OSError as exc:
        LOG.warning("autostart write failed: %s", exc)
        return False, f"레지스트리를 변경하지 못했습니다: {exc}"
