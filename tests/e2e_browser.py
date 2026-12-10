"""실제 브라우저로 엔진 동작을 검증하는 E2E 테스트.

- JS/북마클릿 실행
- iframe 안 클릭 재생
- 엑셀(파일) 다운로드 저장
- 은행 로그인 대기 후 이어서 실행

Windows(Edge) / 브라우저가 있는 환경에서 실행:
    python tests/e2e_browser.py
브라우저가 전혀 없으면 SKIP(종료코드 0), WONY_E2E_STRICT=1 이면 실패로 처리.
"""

from __future__ import annotations

import functools
import http.server
import os
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def serve(directory: Path):
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(directory))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    data = Path(tempfile.mkdtemp(prefix="wony-e2e-"))
    os.environ["WONY_DATA_DIR"] = str(data)
    os.environ["WONY_PROFILE_DIR"] = str(data / "profile")

    from app.engine import Engine
    from app.store import Store

    store = Store(base=data / "data")
    store.update_settings({"defaultDownloadDir": str(data / "downloads")})
    engine = Engine(store)

    httpd = serve(ROOT / "tests" / "fixture")
    port = httpd.server_address[1]
    base = f"http://127.0.0.1:{port}"

    checks: list[tuple[str, bool, str]] = []

    def expect(name: str, ok: bool, detail: object = "") -> None:
        checks.append((name, bool(ok), str(detail)[:300]))
        print(("[OK]   " if ok else "[FAIL] ") + name + ("" if ok else f"  -> {detail}"))

    def run_task(name: str, payload: dict) -> dict:
        task = store.add({"name": name, **payload})
        engine._do_run({"task_id": task["id"], "trigger": "manual"})
        last = store.get(task["id"]).get("lastRun") or {}
        print(f"       {name}: {last.get('status')} · {last.get('message')}")
        return last

    last = run_task(
        "e2e-script",
        {
            "startUrl": base + "/index.html",
            "mode": "script",
            "windowMode": "background",
            "settleSeconds": 6,
            "script": "javascript:(()=>{document.querySelector('#finish').click();window._AUTO_RUNNER_DONE='script-ok';})()",
        },
    )
    if "브라우저를 실행하지 못했습니다" in (last.get("message") or ""):
        print("SKIP: 사용할 수 있는 브라우저가 없습니다.")
        httpd.shutdown()
        return 0 if not os.environ.get("WONY_E2E_STRICT") else 1
    expect("JS/북마클릿 실행", last.get("status") == "success", last)

    last = run_task(
        "e2e-iframe-steps",
        {
            "startUrl": base + "/index.html",
            "mode": "steps",
            "windowMode": "background",
            "steps": [
                {"type": "goto", "url": base + "/index.html"},
                {"type": "click", "selector": "#inner-btn", "frameUrl": base + "/frame.html", "description": "iframe 버튼"},
                {"type": "click", "selector": "#finish", "description": "메인 완료"},
            ],
        },
    )
    expect("iframe 안 클릭 재생", last.get("status") == "success", last)

    last = run_task(
        "e2e-iframe-verify",
        {
            "startUrl": base + "/index.html",
            "mode": "script",
            "windowMode": "background",
            "settleSeconds": 5,
            "script": "window._AUTO_RUNNER_DONE = localStorage.getItem('innerClicked') === '1' ? 'iframe-ok' : 'iframe-missing';",
        },
    )
    expect("iframe 클릭이 실제로 반영됨", "iframe-ok" in (last.get("message") or ""), last)

    last = run_task(
        "e2e-arrow-script",
        {
            "startUrl": base + "/index.html",
            "mode": "script",
            "windowMode": "background",
            "settleSeconds": 5,
            "script": "() => { window._AUTO_RUNNER_DONE = 'arrow-ok'; }",
        },
    )
    expect("함수(화살표) 형태 코드 실행", "arrow-ok" in (last.get("message") or ""), last)

    last = run_task(
        "e2e-download",
        {
            "startUrl": base + "/download.html",
            "mode": "steps",
            "windowMode": "background",
            "steps": [
                {"type": "goto", "url": base + "/download.html"},
                {"type": "click", "selector": "#dl-link", "description": "엑셀 저장"},
                {"type": "click", "selector": "#csv-link", "description": "CSV 저장"},
            ],
        },
    )
    downloads = last.get("downloads") or []
    saved_ok = len(downloads) >= 1 and all(Path(p).exists() for p in downloads)
    xlsx = [p for p in downloads if p.lower().endswith(".xlsx")]
    expect("다운로드 파일 저장", last.get("status") == "success" and saved_ok and xlsx, downloads)

    last = run_task(
        "e2e-login-wait",
        {
            "startUrl": base + "/login.html",
            "mode": "steps",
            "windowMode": "background",
            "steps": [
                {"type": "goto", "url": base + "/login.html"},
                {"type": "wait_for_login", "url": "main.html", "timeoutMs": 40000},
                {"type": "click", "selector": "#done-btn", "description": "계좌조회"},
            ],
        },
    )
    logs = " ".join(row.get("m", "") for row in (last.get("logs") or []))
    expect("은행 로그인 대기 후 이어서 실행", last.get("status") == "success" and "로그인 확인됨" in logs, last.get("message"))

    httpd.shutdown()
    failed = [name for name, ok, _ in checks if not ok]
    print()
    print(f"총 {len(checks)}개 검사 · 실패 {len(failed)}개")
    if failed:
        print("실패:", ", ".join(failed))
        return 1
    print("E2E PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
