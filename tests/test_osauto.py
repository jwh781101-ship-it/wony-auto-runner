import sys

import pytest

from app import osauto


def test_null_backend_is_friendly():
    backend = osauto.NullBackend()
    pointer = backend.pointer_position()
    assert pointer["ok"] is False
    assert "Windows" in pointer["message"]
    with pytest.raises(RuntimeError, match="Windows"):
        backend.screen_click(10, 10)
    with pytest.raises(RuntimeError, match="Windows"):
        backend.focus_window("Chrome")
    assert backend.list_windows() == []


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="Windows 전용")
def test_windows_backend_pointer_and_windows():
    backend = osauto.WindowsBackend()
    pointer = backend.pointer_position()
    assert pointer["ok"] is True
    assert isinstance(pointer["x"], int)
    size = backend.screen_size()
    assert size and size[0] > 0 and size[1] > 0
    windows = backend.list_windows()
    assert isinstance(windows, list)
    for item in windows:
        assert isinstance(item.get("title"), str)
        assert isinstance(item.get("hwnd"), int)


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="Windows 전용")
def test_windows_backend_thumb_capture():
    backend = osauto.WindowsBackend()
    point = backend.pointer_position()
    thumb = backend.capture_thumb(point["x"], point["y"])
    if thumb is not None:
        assert thumb.startswith("data:image/png;base64,")


def test_backend_auto_is_null_on_linux():
    if sys.platform.startswith("win"):
        pytest.skip("Windows")
    assert isinstance(osauto.backend(), osauto.NullBackend)


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="Windows 전용")
def test_windows_open_url_brings_new_browser_window_forward(monkeypatch):
    """프로필로 열었을 때 — 새로 뜬 창을 골라 앞으로 가져오는지."""
    backend = osauto.WindowsBackend()
    old = {"hwnd": 1, "title": "기존 - Chrome", "process": "chrome.exe", "minimized": False,
           "maximized": True, "foreground": True, "z": 0}
    new = {"hwnd": 2, "title": "새 탭 - Chrome", "process": "chrome.exe", "minimized": False,
           "maximized": False, "foreground": False, "z": 0}
    frames = [[old], [new, old]]
    monkeypatch.setattr(backend, "list_windows", lambda: frames.pop(0) if frames else [new, old])
    activated: list[int] = []
    monkeypatch.setattr(
        backend, "_activate_hwnd", lambda hwnd, maximize=None: (activated.append(hwnd) or True)
    )
    seen: dict[str, str] = {}

    def fake_chrome_open(url, browser, profile="", profile_name="", env=None, focus=None):
        seen["url"] = url
        info = focus("chrome.exe", url) if focus else None
        return {"ok": True, "browser": browser, "focus": info, "message": "열었습니다."}

    monkeypatch.setattr(osauto.chrome_profiles, "open_url", fake_chrome_open)
    result = backend.open_url("https://example.com", "chrome", "Default")
    assert seen["url"] == "https://example.com"
    assert activated == [2]
    assert result["focus"]["ok"] is True


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="Windows 전용")
def test_windows_open_url_auto_restores_minimized_browser(monkeypatch):
    """기본 브라우저로 열었을 때 — 최소화된 브라우저 창을 찾아 복원하는지."""
    backend = osauto.WindowsBackend()
    minimized = {"hwnd": 5, "title": "네이버 - Whale", "process": "whale.exe", "minimized": True,
                 "maximized": False, "foreground": False, "z": 0}
    frames = [[], [minimized]]
    monkeypatch.setattr(backend, "list_windows", lambda: frames.pop(0) if frames else [])
    activated: list[int] = []
    monkeypatch.setattr(
        backend, "_activate_hwnd", lambda hwnd, maximize=None: (activated.append(hwnd) or True)
    )
    monkeypatch.setattr(osauto.os, "startfile", lambda target: None, raising=False)
    result = backend.open_url("https://naver.com")
    assert activated == [5]
    assert result["ok"] is True
    assert "앞으로 가져왔" in result["message"]
