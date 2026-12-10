"""작업/설정 저장소. %LOCALAPPDATA%\\WonyAutoRunner 아래 JSON 파일로 보관한다."""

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
    "defaultDownloadDir": "",
    "openDashboardOnStart": True,
    "browserChannel": "auto",
    "keepRunHistory": 300,
    "minimizeToTray": True,
    # v2: PC ↔ 브라우저 확장 로컬 브리지
    "bridgeEnabled": True,
    "bridgePort": 17891,
}

EXPORT_FORMAT = "wony-auto-runner/tasks"
EXPORT_VERSION = 1


def new_id(prefix: str = "t") -> str:
    return prefix + secrets.token_hex(4)


def blank_task() -> dict:
    return {
        "id": "",
        "name": "",
        "note": "",
        "startUrl": "",
        "mode": "script",
        "script": "",
        "waitFor": "",
        "timeoutSeconds": 600,
        "settleSeconds": 20,
        "steps": [],
        "windowMode": "visible",
        "waitForLogin": False,
        "loginUrl": "",
        "loginSelector": "",
        "loginTimeoutMin": 10,
        "schedule": {"type": "manual", "time": "09:00"},
        "downloadDir": "",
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


def normalize_task(raw: dict, keep_id: bool = True) -> dict:
    task = blank_task()
    if isinstance(raw, dict):
        task.update({k: v for k, v in raw.items() if k in task})
    task["name"] = str(task.get("name") or "").strip()[:80] or "이름 없는 작업"
    task["note"] = str(task.get("note") or "").strip()[:500]
    task["startUrl"] = str(task.get("startUrl") or "").strip()
    task["mode"] = "steps" if task.get("mode") == "steps" else "script"
    task["script"] = str(task.get("script") or "")
    task["waitFor"] = str(task.get("waitFor") or "").strip()
    task["timeoutSeconds"] = _to_int(task.get("timeoutSeconds"), 600, 10, 7200)
    task["settleSeconds"] = _to_int(task.get("settleSeconds"), 20, 3, 600)
    task["windowMode"] = "background" if task.get("windowMode") == "background" else "visible"
    task["waitForLogin"] = bool(task.get("waitForLogin", False))
    task["loginUrl"] = str(task.get("loginUrl") or "").strip()
    task["loginSelector"] = str(task.get("loginSelector") or "").strip()
    task["loginTimeoutMin"] = _to_int(task.get("loginTimeoutMin"), 10, 1, 60)
    task["downloadDir"] = str(task.get("downloadDir") or "").strip()
    task["enabled"] = bool(task.get("enabled", True))
    task["schedule"] = sched.normalize(task.get("schedule"))
    task["steps"] = normalize_steps(task.get("steps"))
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


STEP_TYPES = (
    "goto",
    "click",
    "fill",
    "press",
    "select",
    "wait",
    "waitFor",
    "scroll",
    "screenshot",
    "wait_for_login",
    # v2: PC(OS) 자동화
    "launch_app",
    "screen_click",
    "type_text",
    "key_press",
    "open_url",
    "download_url",
    # v2: 브라우저 확장(현재 창) 연동
    "browser_bookmark",
    "browser_steps",
)

#: Playwright(새 창)로 실행하는 기존 웹 단계
LEGACY_BROWSER_STEPS = {"goto", "click", "fill", "press", "select", "waitFor", "scroll", "screenshot"}
#: PC 프로그램이 직접 하는 단계
OS_STEPS = {"launch_app", "screen_click", "type_text", "key_press", "open_url", "download_url", "wait"}
#: 브라우저 확장에 맡기는 단계
BRIDGE_STEPS = {"browser_bookmark", "browser_steps", "wait_for_login"}


def normalize_steps(raw: Any, depth: int = 0) -> list[dict]:
    steps: list[dict] = []
    if not isinstance(raw, list) or depth > 3:
        return steps
    for item in raw:
        if not isinstance(item, dict):
            continue
        stype = str(item.get("type") or item.get("action") or "").strip()
        if stype not in STEP_TYPES:
            continue
        step: dict[str, Any] = {
            "type": stype,
            "description": str(item.get("description") or "")[:200],
            "enabled": item.get("enabled") is not False,
        }
        if stype in ("click", "fill", "press", "select", "waitFor", "scroll"):
            step["selector"] = str(item.get("selector") or "").strip()
        if stype in ("goto", "wait_for_login"):
            step["url"] = str(item.get("url") or "").strip()
        # iframe 안에서 기록된 단계: 프레임 주소/프레임 요소 선택자로 재생 위치를 찾는다
        if item.get("frameUrl"):
            step["frameUrl"] = str(item.get("frameUrl"))[:1000]
        if item.get("frameSelector"):
            step["frameSelector"] = str(item.get("frameSelector"))[:500]
        if stype == "wait_for_login":
            step["timeoutMs"] = _to_int(item.get("timeoutMs"), 600000, 30000, 3_600_000)
            step["message"] = str(item.get("message") or "")[:200]
            step["selector"] = str(item.get("selector") or "").strip()
        if stype in ("fill", "select"):
            step["value"] = str(item.get("value") or "")
            if item.get("secret"):
                step["secret"] = True
            if item.get("secretRef"):
                step["secretRef"] = str(item.get("secretRef"))[:40]
        if stype == "press":
            step["key"] = str(item.get("key") or "Enter")
        if stype in ("wait", "scroll"):
            step["ms"] = _to_int(item.get("ms"), 1000, 0, 600000)
        if stype == "scroll":
            step["amount"] = _to_int(item.get("amount"), 600, -20000, 20000)
        if item.get("pauseAfterMs"):
            step["pauseAfterMs"] = _to_int(item.get("pauseAfterMs"), 0, 0, 60000)
        if item.get("timeoutMs") and stype not in ("wait_for_login", "browser_steps"):
            step["timeoutMs"] = _to_int(item.get("timeoutMs"), 30000, 1000, 300000)

        # ---------------------------------------------------- v2: PC 자동화
        if stype == "launch_app":
            step["path"] = str(item.get("path") or "").strip().strip('"')[:500]
            step["args"] = str(item.get("args") or "")[:500]
            step["cwd"] = str(item.get("cwd") or "").strip()[:500]
            step["wait"] = bool(item.get("wait"))
            step["waitSeconds"] = _to_int(item.get("waitSeconds"), 20, 1, 600)
        if stype == "screen_click":
            step["x"] = _to_int(item.get("x"), 0, 0, 100000)
            step["y"] = _to_int(item.get("y"), 0, 0, 100000)
            button = str(item.get("button") or "left").lower()
            step["button"] = button if button in ("left", "double", "right", "middle") else "left"
        if stype == "type_text":
            step["text"] = str(item.get("text") or "")[:2000]
            if item.get("secretRef"):
                step["secretRef"] = str(item.get("secretRef"))[:40]
            step["intervalMs"] = _to_int(item.get("intervalMs"), 12, 0, 1000)
        if stype == "key_press":
            step["keys"] = str(item.get("keys") or "Enter")[:40]
        if stype == "open_url":
            step["url"] = str(item.get("url") or "").strip()
            mode = str(item.get("mode") or "current").lower()
            step["mode"] = "default" if mode == "default" else "current"
            step["keepCurrentPage"] = item.get("keepCurrentPage") is not False
        if stype == "download_url":
            step["url"] = str(item.get("url") or "").strip()
            step["filename"] = str(item.get("filename") or "").strip()[:200]
            step["dir"] = str(item.get("dir") or "").strip()[:500]

        # ---------------------------------------------------- v2: 브라우저 확장
        if stype == "browser_bookmark":
            step["title"] = str(item.get("title") or item.get("bookmarkTitle") or "").strip()[:200]
            step["url"] = str(item.get("url") or "").strip()
            step["waitDoneMs"] = _to_int(item.get("waitDoneMs"), 0, 0, 900000)
        if stype == "browser_steps":
            step["steps"] = normalize_steps(item.get("steps"), depth + 1)
            step["startUrl"] = str(item.get("startUrl") or "").strip()
            step["keepCurrentPage"] = item.get("keepCurrentPage") is not False
            step["waitForLogin"] = bool(item.get("waitForLogin"))
            step["timeoutSeconds"] = _to_int(item.get("timeoutSeconds"), 600, 10, 7200)
        steps.append(step)
    return steps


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
            self._settings = merged

    def save_tasks(self) -> None:
        with self.lock:
            atomic_write_json(self.tasks_path, {"version": 1, "tasks": self._tasks})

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
                if key == "keepRunHistory":
                    value = _to_int(value, 300, 20, 5000)
                if key in ("autostart", "openDashboardOnStart", "minimizeToTray", "bridgeEnabled"):
                    value = bool(value)
                if key in ("defaultDownloadDir", "browserChannel"):
                    value = str(value or "").strip()
                if key == "bridgePort":
                    value = _to_int(value, 17891, 1024, 65535)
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
            task["order"] = (max([t.get("order", 0) for t in self._tasks], default=0)) + 1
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
                    if key in merged and key not in ("id", "createdAt"):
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

    # ------------------------------------------------------------------ runs
    def record_run(self, record: dict) -> None:
        with self.lock:
            append_jsonl(self.runs_path, record)
            trim_jsonl(self.runs_path, keep=int(self._settings.get("keepRunHistory", 300)) * 5)

    def recent_runs(self, limit: int = 100) -> list[dict]:
        return tail_jsonl(self.runs_path, limit=limit)

    # ------------------------------------------------------------------ import/export
    def export_payload(self, include_secrets: bool = False) -> dict:
        tasks = []
        for task in self.tasks():
            item = copy.deepcopy(task)
            item.pop("lastRun", None)
            item.pop("lastSlot", None)
            item.pop("createdAt", None)
            item.pop("updatedAt", None)
            # 기본값: 비밀번호 값은 내보내지 않는다(이름만 남긴다).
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
    """내보내기용 단계 사본 — 비밀번호 값은 빼고 이름(secretRef)만 남긴다."""
    out: list[dict] = []
    for step in steps if isinstance(steps, list) else []:
        if not isinstance(step, dict):
            continue
        item = copy.deepcopy(step)
        if item.get("secretRef"):
            item.pop("text", None)
        if item.get("secret"):
            item["value"] = ""
        if isinstance(item.get("steps"), list):
            item["steps"] = scrub_steps(item["steps"])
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
