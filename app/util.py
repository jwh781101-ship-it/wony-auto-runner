"""공용 유틸: 로깅, JSON 입출력, 시간/문자열 처리."""

from __future__ import annotations

import json
import logging
import os
import sys
import tempfile
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .paths import logs_dir

LOG = logging.getLogger("wony")

_configured = False
_config_lock = threading.Lock()


class _SafeFormatter(logging.Formatter):
    pass


def setup_logging(verbose: bool = False) -> logging.Logger:
    global _configured
    with _config_lock:
        if _configured:
            return LOG
        LOG.setLevel(logging.DEBUG if verbose else logging.INFO)
        LOG.propagate = False
        try:
            from logging.handlers import RotatingFileHandler

            handler = RotatingFileHandler(
                logs_dir() / "app.log", maxBytes=2_000_000, backupCount=4, encoding="utf-8"
            )
            handler.setFormatter(_SafeFormatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
            LOG.addHandler(handler)
        except Exception:  # noqa: BLE001 - 로그 파일을 못 만들어도 앱은 떠야 한다
            pass
        if sys.stderr is not None and not getattr(sys, "frozen", False):
            stream = logging.StreamHandler()
            stream.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            LOG.addHandler(stream)
        LOG.addHandler(logging.NullHandler())
        _configured = True
        return LOG


def now() -> datetime:
    return datetime.now()


def iso(dt: datetime | None = None) -> str:
    return (dt or now()).isoformat(timespec="seconds")


def parse_iso(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def human_duration(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    seconds = float(seconds)
    if seconds < 60:
        return f"{seconds:.1f}초"
    minutes = int(seconds // 60)
    rest = int(round(seconds % 60))
    if minutes < 60:
        return f"{minutes}분 {rest}초"
    hours = minutes // 60
    return f"{hours}시간 {minutes % 60}분"


def read_json(path: Path, default: Any = None) -> Any:
    try:
        with path.open("r", encoding="utf-8") as fp:
            return json.load(fp)
    except (OSError, ValueError):
        return default


def atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            json.dump(data, fp, ensure_ascii=False, indent=2)
            fp.flush()
            os.fsync(fp.fileno())
        os.replace(tmp_name, path)
    finally:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass


def append_jsonl(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fp:
        fp.write(json.dumps(record, ensure_ascii=False) + "\n")


def tail_jsonl(path: Path, limit: int = 200) -> list[dict]:
    if not path.exists():
        return []
    rows: list[dict] = []
    try:
        with path.open("r", encoding="utf-8") as fp:
            for line in fp:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return []
    return list(reversed(rows[-limit:]))


def trim_jsonl(path: Path, keep: int = 2000) -> None:
    """오래된 실행 기록을 잘라 파일이 무한히 커지지 않게 한다."""
    try:
        if not path.exists() or path.stat().st_size < 300_000:
            return
        lines = path.read_text(encoding="utf-8").splitlines()[-keep:]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


def mask_text(text: str | None, limit: int = 300) -> str:
    if not text:
        return ""
    text = str(text)
    return text if len(text) <= limit else text[:limit] + "…"


def ago_text(dt: datetime | None, base: datetime | None = None) -> str:
    if dt is None:
        return "-"
    base = base or now()
    delta = base - dt
    sec = delta.total_seconds()
    if sec < 0:
        return "곧"
    if sec < 60:
        return "방금"
    if sec < 3600:
        return f"{int(sec // 60)}분 전"
    if sec < 86400:
        return f"{int(sec // 3600)}시간 전"
    return f"{delta.days}일 전"


def weekday_kr(idx: int) -> str:
    return ["월", "화", "수", "목", "금", "토", "일"][idx % 7]


def add_days(dt: datetime, days: int) -> datetime:
    return dt + timedelta(days=days)
