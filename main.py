"""WonyAutoRunner 실행 진입점.

사용:
    WonyAutoRunner.exe                 # 트레이 + 대시보드
    WonyAutoRunner.exe --smoke-test    # 빌드 검증(CI)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import urllib.request
import webbrowser

from app.engine import Engine
from app.paths import data_dir, IS_WINDOWS
from app.server import AppServer
from app.store import Store
from app.util import LOG, atomic_write_json, iso, read_json, setup_logging
from app.version import APP_NAME, VERSION

DEFAULT_PORT = 8765
DOWNLOAD_URL = "https://github.com/jwh781101-ship-it/wony-auto-runner/releases/latest"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog=APP_NAME, add_help=True)
    parser.add_argument("--port", type=int, default=0, help="대시보드 포트 (기본 8765)")
    parser.add_argument("--no-browser", action="store_true", help="대시보드를 자동으로 열지 않음")
    parser.add_argument("--no-tray", action="store_true", help="트레이 아이콘 없이 실행")
    parser.add_argument("--smoke-test", action="store_true", help="빌드 검증 모드로 실행 후 종료")
    parser.add_argument("--smoke-out", default="", help="스모크 테스트 결과 JSON 경로")
    parser.add_argument("--data-dir", default="", help="데이터 폴더 재정의")
    parser.add_argument("--version", action="store_true", help="버전 출력")
    parser.add_argument("--verbose", action="store_true", help="자세한 로그")
    return parser.parse_args(argv)


def existing_instance() -> int:
    info = read_json(data_dir() / "instance.json", {})
    try:
        port = int(info.get("port") or 0)
    except (TypeError, ValueError):
        return 0
    if not port:
        return 0
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1.5) as response:
            payload = json.loads(response.read().decode("utf-8"))
            if payload.get("app") == APP_NAME:
                return port
    except Exception:  # noqa: BLE001
        return 0
    return 0


def write_instance(port: int) -> None:
    try:
        atomic_write_json(
            data_dir() / "instance.json",
            {"port": port, "pid": os.getpid(), "startedAt": iso(), "version": VERSION},
        )
    except OSError:
        pass


def clear_instance() -> None:
    try:
        path = data_dir() / "instance.json"
        if path.exists():
            path.unlink()
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.data_dir:
        os.environ["WONY_DATA_DIR"] = args.data_dir
    setup_logging(args.verbose)

    if args.version:
        LOG.info("%s %s", APP_NAME, VERSION)
        return 0

    if args.smoke_test:
        from app.smoke import run_smoke

        return run_smoke(port=args.port or 8799, out_path=args.smoke_out or None)

    running_port = existing_instance()
    if running_port and not args.port:
        LOG.info("already running on %s", running_port)
        webbrowser.open(f"http://127.0.0.1:{running_port}/")
        return 0

    store = Store()
    engine = Engine(store)
    quit_event = threading.Event()
    holder: dict = {"server": None, "icon": None}

    def shutdown() -> None:
        if quit_event.is_set():
            return
        quit_event.set()
        try:
            engine.shutdown()
        except Exception:  # noqa: BLE001
            pass
        server = holder.get("server")
        if server is not None:
            try:
                server.stop()
            except Exception:  # noqa: BLE001
                pass
        icon = holder.get("icon")
        if icon is not None:
            try:
                icon.stop()
            except Exception:  # noqa: BLE001
                pass
        clear_instance()
        LOG.info("shutdown complete")

    base_port = args.port or DEFAULT_PORT
    server = AppServer(store, engine, port=base_port, on_quit=shutdown)
    holder["server"] = server
    last_error: Exception | None = None
    for offset in range(25):
        try:
            server.port = base_port + offset
            server.start()
            last_error = None
            break
        except OSError as exc:
            last_error = exc
            time.sleep(0.15)
    if last_error is not None:
        LOG.error("dashboard port unavailable: %s", last_error)
        return 3

    write_instance(server.port)
    engine.start()
    LOG.info("%s %s started on %s", APP_NAME, VERSION, server.url)

    if not args.no_browser:
        try:
            webbrowser.open(server.url)
        except Exception:  # noqa: BLE001
            pass

    tray_ok = False
    if IS_WINDOWS and not args.no_tray:
        from app.tray import run_tray

        def _quit():
            shutdown()

        holder["icon"] = None
        try:
            import pystray  # noqa: F401

            tray_ok = run_tray(engine, server.url, _quit, holder)
        except Exception as exc:  # noqa: BLE001
            LOG.warning("tray start failed: %s", exc)
            tray_ok = False

    if not tray_ok:
        LOG.info("running without tray; quit from dashboard or Ctrl+C")
        try:
            while not quit_event.wait(0.5):
                pass
        except KeyboardInterrupt:
            shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
