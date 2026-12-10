import os
import socket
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
    monkeypatch.setenv("WONY_PROFILE_DIR", str(tmp_path / "appdata" / "browser-profile"))
    yield


@pytest.fixture
def store(tmp_path):
    from app.store import Store

    return Store(base=tmp_path / "data")


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def server(store):
    from app.engine import Engine
    from app.server import AppServer

    store.update_settings({"bridgePort": free_port()})
    engine = Engine(store)
    engine.start_bridge()
    srv = AppServer(store, engine, port=0)
    srv.start()
    yield srv
    srv.stop()
    engine.shutdown()
