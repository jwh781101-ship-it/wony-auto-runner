import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    """모든 테스트가 실제 %LOCALAPPDATA% 대신 임시 폴더를 쓰게 한다."""
    monkeypatch.setenv("WONY_DATA_DIR", str(tmp_path / "appdata"))
    yield


class FakeBackend:
    """Windows 없이 엔진을 검증하는 가짜 PC 백엔드."""

    name = "fake"
    platform = "test"

    def __init__(self):
        self.calls = []
        self.windows = [
            {"hwnd": 1, "title": "카카오톡", "process": "KakaoTalk.exe", "minimized": False, "maximized": False},
            {"hwnd": 2, "title": "네이버 - Chrome", "process": "chrome.exe", "minimized": False, "maximized": True},
        ]

    def pointer_position(self):
        self.calls.append(("pointer",))
        return {"ok": True, "x": 120, "y": 340, "screen": {"width": 1920, "height": 1080}}

    def screen_click(self, x, y, button="left"):
        self.calls.append(("click", x, y, button))
        return {"ok": True, "x": x, "y": y, "button": button}

    def scroll(self, delta=-360, x=None, y=None):
        self.calls.append(("scroll", delta, x, y))
        return {"ok": True, "delta": delta}

    def type_text(self, text, interval_ms=12):
        self.calls.append(("type", text))
        return {"ok": True, "length": len(text)}

    def paste_text(self, text):
        self.calls.append(("paste", text))
        return {"ok": True, "length": len(text)}

    def press_keys(self, keys):
        self.calls.append(("keys", keys))
        return {"ok": True}

    def launch_app(self, path, args="", cwd="", wait=False, wait_seconds=20):
        self.calls.append(("launch", path))
        return {"ok": True, "pid": 123, "message": "실행했습니다"}

    def open_url(self, url, browser="auto", profile="", profile_name=""):
        self.calls.append(("url", url, browser, profile))
        return {"ok": True, "message": "열었습니다"}

    def list_windows(self):
        self.calls.append(("windows",))
        return list(self.windows)

    def focus_window(self, query, maximize=True):
        self.calls.append(("focus", query, maximize))
        if "없는" in query:
            raise RuntimeError(f"'{query}' 창을 찾지 못했습니다.")
        return {"ok": True, "hwnd": 1, "title": query, "process": "chrome.exe", "message": "앞으로 가져왔습니다"}

    def capture_thumb(self, x, y, radius=70):
        return "data:image/png;base64,AAAA"

    def beep(self):
        self.calls.append(("beep",))


@pytest.fixture
def fake_backend():
    return FakeBackend()


@pytest.fixture
def store(tmp_path):
    from app.store import Store

    return Store(base=tmp_path / "data")


@pytest.fixture
def engine(store, fake_backend):
    from app.engine import Engine
    from app.secrets import SecretStore

    return Engine(store, backend=fake_backend, secrets=SecretStore(base=store.base))


@pytest.fixture
def server(store, engine):
    from app.server import AppServer

    srv = AppServer(store, engine, port=0)
    srv.start()
    engine.start()
    yield srv
    srv.stop()
    engine.shutdown()
