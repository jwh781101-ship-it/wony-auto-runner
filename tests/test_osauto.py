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
