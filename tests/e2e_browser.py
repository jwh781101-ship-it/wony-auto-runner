"""v3 통합 스모크 (CI).

v3 에는 브라우저 자동화 E2E(Playwright/Edge)가 없다. 대신 실제 대시보드·엔진·
API·일시정지 흐름을 한 번에 점검하는 스모크를 실행한다. 기존 CI 단계 이름을
그대로 쓰기 위해 이 파일 이름을 유지한다.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.smoke import run_smoke  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(run_smoke(port=8798))
