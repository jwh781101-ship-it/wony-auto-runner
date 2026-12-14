"""작업/설정 저장소 (v3).

- `%LOCALAPPDATA%\\WonyAutoRunner` 아래 JSON 파일로 보관한다.
- v2 에서 저장한 작업도 조용히 읽어 온다. 브라우저 확장·선택자 단계는
  '직접 조작 기다리기'로 바꾸거나 주소 열기로 바꿔서, 화면에는 어려운 용어가
  남지 않게 한다.
"""

from __future__ import annotations

import copy
import json
import secrets
import threading
from pathlib import Path
from typing import Any

from . import schedule as sched
from .paths import data_dir
from .util import LOG, atomic_write_json, append_jsonl, iso, read_json, tail_jsonl, trim_jsonl

DEFAULT_SETTINGS: dict[str, Any] = {
    "autostart": False,
    "graceMinutes": 15,
    "openDashboardOnStart": True,
    "keepRunHistory": 300,
    "minimizeToTray": True,
}

EXPORT_FORMAT = "wony-auto-runner/tasks"
EXPORT_VERSION = 3

#: v3 블록 — 화면에 보이는 일곱 가지
STEP_TYPES = (
    "open_url",       # 🌐 주소 열기
    "focus_window",   # 🪟 창 앞으로 가져오기
    "screen_click",   # 🖱️ 화면 클릭
    "mouse_scroll",   # 🎡 마우스 스크롤
    "type_text",      # ⌨️ 글자 입력
    "key_press",      # ⌨️ 키 입력
    "wait",           # ⏳ 기다리기
    "pause",          # ⏸️ 직접 조작 기다리기
    "launch_app",     # 🖥 프로그램 실행
    "download_url",   # (이전 작업 호환용) 파일 내려받기
)

BUTTONS = ("left", "double", "right")

#: `🌐 주소 열기` — 어디서 열지. auto=기본 브라우저, chrome/edge=그 브라우저의 고른 프로필.
OPEN_BROWSERS = ("auto", "chrome", "edge")

#: v2 브라우저 확장/새 창 단계 → v3 에서는 직접 조작 대기 안내로 바꾼다.
LEGACY_BROWSER_STEPS = {"click", "fill", "press", "select", "waitFor", "scroll", "screenshot"}
LEGACY_PAUSE_MESSAGE = (
    "이전 버전에서 기록한 브라우저 조작 단계입니다. 지금 열려 있는 화면에서 직접 처리한 뒤 "
    "[계속하기]를 눌러 주세요."
)


def new_id(prefix: str = "t") -> str:
    return prefix + secrets.token_hex(4)


def blank_task() -> dict:
    return {
        "id": "",
        "name": "",
        "note": "",
        "steps": [],
        "schedule": {"type": "manual", "time": "09:00"},
        "timeoutSeconds": 600,
        "enabled": True,
        "createdAt": "",
        "updatedAt": "",
        "lastRun": None,
        "lastSlot": "",
        "order": 0,
    }


def _to_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _to_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _clean_text(value: Any, limit: int) -> str:
    return str(value or "")[:limit]


def _normalize_url(url: Any) -> str:
    text = str(url or "").strip()
    if text and not text.lower().startswith(("http://", "https://", "file://")):
        return "https://" + text
    return text


def _pause_step(message: str, timeout_sec: int = 600) -> dict:
    return {
        "type": "pause",
        "message": message,
        "timeoutSec": _to_int(timeout_sec, 600, 10, 7200),
        "description": "직접 조작 기다리기",
        "enabled": True,
        "migrated": True,
    }


def normalize_steps(raw: Any) -> list[dict]:
    """v3 단계 목록으로 정리한다. v2 단계는 실행 가능한 형태로 조용히 바꾼다."""
    steps: list[dict] = []
    if not isinstance(raw, list):
        return steps
    legacy_added = False
    for item in raw:
        if not isinstance(item, dict):
            continue
        stype = str(item.get("type") or item.get("action") or "").strip()
        common = {
            "type": stype,
            "description": _clean_text(item.get("description"), 200),
            "enabled": item.get("enabled") is not False,
        }

        # ---------------------------------------------------------- 이전 버전 변환
        if stype in ("goto", "browser_goto"):
            stype = "open_url"
            common["type"] = stype
        if stype == "wait_for_login":
            message = str(item.get("message") or "").strip() or (
                "로그인·인증서 비밀번호 입력처럼 직접 해야 하는 일을 마친 뒤 [계속하기]를 눌러 주세요."
            )
            step = _pause_step(message, _to_int(item.get("timeoutMs"), 600000, 10000, 7200000) // 1000)
            step["description"] = common["description"] or "로그인/직접 조작 기다리기"
            step["enabled"] = common["enabled"]
            steps.append(step)
            legacy_added = False
            continue
        if stype == "browser_bookmark":
            title = str(item.get("title") or item.get("bookmarkTitle") or "").strip()
            url = _normalize_url(item.get("url"))
            if url and not title:
                steps.append({**common, "type": "open_url", "url": url})
            else:
                label = f"북마크 '{title}'" if title else "북마크"
                steps.append(_pause_step(f"브라우저에서 {label}을(를) 직접 실행한 뒤 [계속하기]를 눌러 주세요."))
            legacy_added = False
            continue
        if stype == "browser_steps" or stype in LEGACY_BROWSER_STEPS:
            # 연속된 옛 브라우저 단계는 안내 한 번으로 합친다.
            if not legacy_added:
                steps.append(_pause_step(LEGACY_PAUSE_MESSAGE))
                legacy_added = True
            continue

        legacy_added = False
        if stype not in STEP_TYPES:
            continue

        step: dict[str, Any] = dict(common)
        if stype == "open_url":
            step["url"] = _normalize_url(item.get("url"))
            browser = str(item.get("browser") or "auto").strip().lower()
            step["browser"] = browser if browser in OPEN_BROWSERS else "auto"
            profile = _clean_text(item.get("profile"), 80).strip()
            step["profile"] = profile if step["browser"] != "auto" else ""
            step["profileName"] = _clean_text(item.get("profileName"), 120).strip()
        elif stype == "focus_window":
            step["window"] = _clean_text(item.get("window") or item.get("title"), 200).strip()
            step["maximize"] = _to_bool(item.get("maximize"), True)
        elif stype == "screen_click":
            step["x"] = _to_int(item.get("x"), 0, 0, 100000)
            step["y"] = _to_int(item.get("y"), 0, 0, 100000)
            button = str(item.get("button") or "left").lower()
            step["button"] = button if button in BUTTONS else "left"
            step["thumb"] = _clean_text(item.get("thumb"), 300)
        elif stype == "mouse_scroll":
            step["x"] = _to_int(item.get("x"), 0, 0, 100000)
            step["y"] = _to_int(item.get("y"), 0, 0, 100000)
            if "delta" in item:
                delta = _to_int(item.get("delta"), -360, -24000, 24000)
            elif "clicks" in item:
                delta = _to_int(item.get("clicks"), -3, -200, 200) * 120
            else:
                delta = -360
            step["delta"] = delta if delta != 0 else -360
            step["clicks"] = step["delta"] // 120
        elif stype == "type_text":
            step["text"] = _clean_text(item.get("text"), 2000)
            step["secretRef"] = _clean_text(item.get("secretRef"), 40).strip()
            method = str(item.get("method") or "paste").lower()
            step["method"] = "type" if method in ("type", "typing", "keystroke") else "paste"
            step["intervalMs"] = _to_int(item.get("intervalMs"), 12, 0, 1000)
        elif stype == "key_press":
            step["keys"] = _clean_text(item.get("keys") or item.get("key") or "Enter", 60).strip() or "Enter"
        elif stype == "wait":
            ms = item.get("ms")
            if ms is None and item.get("seconds") is not None:
                ms = float(item.get("seconds") or 0) * 1000
            step["ms"] = _to_int(ms, 1000, 0, 3_600_000)
        elif stype == "pause":
            step["message"] = _clean_text(item.get("message"), 300).strip() or (
                "직접 해야 하는 일을 마친 뒤 [계속하기]를 눌러 주세요."
            )
            step["timeoutSec"] = _to_int(item.get("timeoutSec"), 600, 10, 7200)
        elif stype == "launch_app":
            step["path"] = _clean_text(item.get("path"), 500).strip().strip('"')
            step["args"] = _clean_text(item.get("args"), 500)
            step["cwd"] = _clean_text(item.get("cwd"), 500).strip()
            step["wait"] = _to_bool(item.get("wait"), False)
            step["waitSeconds"] = _to_int(item.get("waitSeconds"), 20, 1, 600)
        elif stype == "download_url":
            step["url"] = _normalize_url(item.get("url"))
            step["filename"] = _clean_text(item.get("filename"), 200).strip()
            step["dir"] = _clean_text(item.get("dir"), 500).strip()
        if item.get("pauseAfterMs"):
            step["pauseAfterMs"] = _to_int(item.get("pauseAfterMs"), 0, 0, 60000)
        steps.append(step)
    return steps


def normalize_task(raw: dict, keep_id: bool = True) -> dict:
    task = blank_task()
    if isinstance(raw, dict):
        task.update({k: v for k, v in raw.items() if k in task})
    task["name"] = str(task.get("name") or "").strip()[:80] or "이름 없는 작업"
    task["note"] = str(task.get("note") or "").strip()[:500]
    task["steps"] = normalize_steps(task.get("steps"))
    # v2 의 시작 URL 은 첫 '주소 열기' 단계로 옮긴다.
    legacy_url = _normalize_url(raw.get("startUrl") if isinstance(raw, dict) else "")
    if legacy_url and not any(s.get("type") == "open_url" for s in task["steps"]):
        task["steps"].insert(
            0,
            {
                "type": "open_url",
                "url": legacy_url,
                "description": "시작 주소 열기",
                "enabled": True,
                "migrated": True,
            },
        )
    task["timeoutSeconds"] = _to_int(task.get("timeoutSeconds"), 600, 10, 7200)
    task["enabled"] = _to_bool(task.get("enabled"), True)
    task["schedule"] = sched.normalize(task.get("schedule"))
    task["order"] = _to_int(task.get("order"), 0, 0, 100000)
    if keep_id and task.get("id"):
        task["id"] = str(task["id"])
    else:
        task["id"] = new_id()
    if not task.get("createdAt"):
        task["createdAt"] = iso()
    task["updatedAt"] = iso()
    if not isinstance(task.get("lastRun"), dict):
        task["lastRun"] = None
    task["lastSlot"] = str(task.get("lastSlot") or "")
    return task


def blank_for_template(task: dict) -> dict:
    """템플릿을 새 작업으로 만들 때 id·실행 기록을 비운다."""
    clone = copy.deepcopy(task)
    clone.pop("id", None)
    clone["lastRun"] = None
    clone["lastSlot"] = ""
    clone["createdAt"] = ""
    clone["updatedAt"] = ""
    return clone


class Store:
    def __init__(self, base: Path | None = None) -> None:
        self.base = Path(base) if base else data_dir()
        self.base.mkdir(parents=True, exist_ok=True)
        self.tasks_path = self.base / "tasks.json"
        self.settings_path = self.base / "settings.json"
        self.runs_path = self.base / "logs" / "runs.jsonl"
        self.lock = threading.RLock()
        self._tasks: list[dict] = []
        self._settings: dict = dict(DEFAULT_SETTINGS)
        self.load()

    # ------------------------------------------------------------------ load/save
    def load(self) -> None:
        with self.lock:
            raw = read_json(self.tasks_path, default=None)
            tasks: list[dict] = []
            if isinstance(raw, dict):
                items = raw.get("tasks") or []
            elif isinstance(raw, list):
                items = raw
            else:
                items = []
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict):
                        tasks.append(normalize_task(item))
            tasks.sort(key=lambda t: (t.get("order", 0), t.get("createdAt", "")))
            self._tasks = tasks
            settings = read_json(self.settings_path, default={})
            merged = dict(DEFAULT_SETTINGS)
            if isinstance(settings, dict):
                for key, value in settings.items():
                    if key in DEFAULT_SETTINGS:
                        merged[key] = value
            merged["graceMinutes"] = _to_int(merged.get("graceMinutes"), 15, 0, 720)
            merged["keepRunHistory"] = _to_int(merged.get("keepRunHistory"), 300, 20, 5000)
            for key in ("autostart", "openDashboardOnStart", "minimizeToTray"):
                merged[key] = _to_bool(merged.get(key), bool(DEFAULT_SETTINGS[key]))
            self._settings = merged

    def save_tasks(self) -> None:
        with self.lock:
            atomic_write_json(self.tasks_path, {"version": 3, "tasks": self._tasks})

    def save_settings(self) -> None:
        with self.lock:
            atomic_write_json(self.settings_path, self._settings)

    # ------------------------------------------------------------------ accessors
    @property
    def settings(self) -> dict:
        with self.lock:
            return copy.deepcopy(self._settings)

    def update_settings(self, patch: dict) -> dict:
        with self.lock:
            for key, value in (patch or {}).items():
                if key not in DEFAULT_SETTINGS:
                    continue
                if key == "graceMinutes":
                    value = _to_int(value, 15, 0, 720)
                elif key == "keepRunHistory":
                    value = _to_int(value, 300, 20, 5000)
                else:
                    value = _to_bool(value, bool(DEFAULT_SETTINGS[key]))
                self._settings[key] = value
            self.save_settings()
            return copy.deepcopy(self._settings)

    def tasks(self) -> list[dict]:
        with self.lock:
            return copy.deepcopy(self._tasks)

    def get(self, task_id: str) -> dict | None:
        with self.lock:
            for task in self._tasks:
                if task["id"] == task_id:
                    return copy.deepcopy(task)
        return None

    def add(self, raw: dict) -> dict:
        with self.lock:
            task = normalize_task(raw, keep_id=False)
            task["order"] = max([t.get("order", 0) for t in self._tasks], default=0) + 1
            self._tasks.append(task)
            self.save_tasks()
            return copy.deepcopy(task)

    def update(self, task_id: str, raw: dict) -> dict | None:
        with self.lock:
            for idx, task in enumerate(self._tasks):
                if task["id"] != task_id:
                    continue
                merged = dict(task)
                for key, value in (raw or {}).items():
                    if key in merged and key not in ("id", "createdAt", "lastRun", "lastSlot"):
                        merged[key] = value
                updated = normalize_task(merged, keep_id=True)
                updated["id"] = task_id
                updated["createdAt"] = task.get("createdAt") or iso()
                updated["lastRun"] = task.get("lastRun")
                updated["lastSlot"] = task.get("lastSlot", "")
                self._tasks[idx] = updated
                self.save_tasks()
                return copy.deepcopy(updated)
        return None

    def patch(self, task_id: str, patch: dict) -> dict | None:
        """lastRun/lastSlot/enabled 처럼 내부 상태만 갱신."""
        with self.lock:
            for task in self._tasks:
                if task["id"] != task_id:
                    continue
                task.update(patch)
                self.save_tasks()
                return copy.deepcopy(task)
        return None

    def delete(self, task_id: str) -> bool:
        with self.lock:
            before = len(self._tasks)
            self._tasks = [t for t in self._tasks if t["id"] != task_id]
            if len(self._tasks) != before:
                self.save_tasks()
                return True
        return False

    def reorder(self, task_id: str, delta: int) -> list[dict]:
        with self.lock:
            ids = [t["id"] for t in self._tasks]
            if task_id not in ids:
                return self.tasks()
            index = ids.index(task_id)
            target = max(0, min(len(self._tasks) - 1, index + int(delta)))
            if target != index:
                task = self._tasks.pop(index)
                self._tasks.insert(target, task)
            for order, task in enumerate(self._tasks, 1):
                task["order"] = order
            self.save_tasks()
            return self.tasks()

    # ------------------------------------------------------------------ runs
    def record_run(self, record: dict) -> None:
        with self.lock:
            append_jsonl(self.runs_path, record)
            trim_jsonl(self.runs_path, keep=int(self._settings.get("keepRunHistory", 300)) * 5)

    def recent_runs(self, limit: int = 100) -> list[dict]:
        return tail_jsonl(self.runs_path, limit=limit)

    # ------------------------------------------------------------------ import/export
    def export_payload(
        self, include_secrets: bool = False, task_ids: list[str] | set[str] | None = None
    ) -> dict:
        wanted = {str(tid) for tid in task_ids} if task_ids else None
        tasks = []
        for task in self.tasks():
            if wanted is not None and str(task.get("id") or "") not in wanted:
                continue
            item = copy.deepcopy(task)
            item.pop("lastRun", None)
            item.pop("lastSlot", None)
            item.pop("createdAt", None)
            item.pop("updatedAt", None)
            if not include_secrets:
                item["steps"] = scrub_steps(item.get("steps") or [])
            tasks.append(item)
        return {
            "app": "WonyAutoRunner",
            "format": EXPORT_FORMAT,
            "version": EXPORT_VERSION,
            "exportedAt": iso(),
            "secretsIncluded": bool(include_secrets),
            "tasks": tasks,
        }

    def import_payload(self, payload: Any) -> tuple[list[dict], list[str]]:
        """여러 형태(내보내기 파일/배열/단일 작업)를 받아 추가한다."""
        added: list[dict] = []
        skipped: list[str] = []
        items: list[Any] = []
        if isinstance(payload, dict) and isinstance(payload.get("tasks"), list):
            items = payload["tasks"]
        elif isinstance(payload, list):
            items = payload
        elif isinstance(payload, dict) and (payload.get("name") or payload.get("startUrl")):
            items = [payload]
        else:
            raise ValueError("작업 목록 JSON 형식이 아닙니다.")
        for raw in items:
            if not isinstance(raw, dict):
                skipped.append("형식이 올바르지 않은 항목")
                continue
            if not str(raw.get("name") or "").strip():
                skipped.append("이름 없는 항목")
                continue
            raw = dict(raw)
            raw.pop("id", None)
            added.append(self.add(raw))
        return added, skipped


def parse_import_bytes(data: bytes) -> Any:
    text = data.decode("utf-8-sig", errors="replace").strip()
    if not text:
        raise ValueError("빈 파일입니다.")
    return json.loads(text)


def scrub_steps(steps: Any) -> list[dict]:
    """내보내기용 사본 — 비밀번호 값은 빼고 이름(secretRef)만 남긴다."""
    out: list[dict] = []
    for step in steps if isinstance(steps, list) else []:
        if not isinstance(step, dict):
            continue
        item = copy.deepcopy(step)
        if item.get("secretRef"):
            item.pop("text", None)
        out.append(item)
    return out


def summarize_run(task: dict, status: str, message: str, duration: float, trigger: str) -> dict:
    return {
        "ts": iso(),
        "taskId": task.get("id"),
        "name": task.get("name"),
        "trigger": trigger,
        "status": status,
        "message": message,
        "durationSec": round(duration, 1),
    }


LOG.debug("store module loaded")
