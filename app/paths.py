"""실행 환경별 경로 계산 (개발 실행 / PyInstaller onefile 공통)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .version import APP_NAME

IS_WINDOWS = sys.platform.startswith("win")


def bundle_root() -> Path:
    """PyInstaller로 묶였으면 임시 전개 폴더, 아니면 저장소 루트."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent.parent


def resource(*parts: str) -> Path:
    return bundle_root().joinpath(*parts)


def data_dir() -> Path:
    """사용자별 데이터 폴더. WONY_DATA_DIR 환경변수로 재정의할 수 있다."""
    override = os.environ.get("WONY_DATA_DIR")
    if override:
        path = Path(override).expanduser()
    elif IS_WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        path = Path(base) / APP_NAME
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        path = Path(base) / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def profile_dir() -> Path:
    explicit = os.environ.get("WONY_PROFILE_DIR")
    path = Path(explicit).expanduser() if explicit else data_dir() / "browser-profile"
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir() -> Path:
    path = data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def runs_dir() -> Path:
    path = data_dir() / "runs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_download_root() -> Path:
    """%USERPROFILE%\\Downloads\\WonyAutoRunner (Windows) / ~/Downloads/WonyAutoRunner."""
    downloads = Path.home() / "Downloads"
    if not downloads.exists():
        downloads = Path.home()
    return downloads / APP_NAME


def safe_name(name: str) -> str:
    """Windows 파일/폴더 이름으로 쓸 수 없게 만드는 문자를 제거."""
    cleaned = "".join("_" if ch in '\\/:*?"<>|' else ch for ch in (name or "")).strip().strip(".")
    cleaned = " ".join(cleaned.split())
    return cleaned[:60] or "작업"


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path
