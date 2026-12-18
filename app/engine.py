"""자동화 실행 엔진 (v3).

브라우저를 새로 띄우지 않는다. 지금 켜 둔 크롬/엣지에 주소만 열어 주고,
사람이 하듯 마우스·키보드·창 제어를 실행한다.
"""

from __future__ import annotations

import os
import queue
import threading
import time
import traceback
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import osauto
from . import schedule as sched
from .paths import default_download_root, safe_name
from .secrets import SecretStore
from .store import Store, summarize_run
from .util import LOG, human_duration, iso, mask_text, now
from .version import APP_NAME


class StepError(Exception):
    """단계 하나가 실패했을 때."""


class RunStopped(Exception):
    """사용자가 중지했을 때."""


def clean_filename(name: str) -> str:
    cleaned = "".join("_" if ch in '\\/:*?"<>|' else ch for ch in (name or "")).strip().strip(".")
    return cleaned[:120] or "download"


def _step_label(step: dict) -> str:
    stype = step.get("type")
    if stype == "open_url":
        browser = str(step.get("browser") or "auto").lower()
        if browser not in ("auto", ""):
            label = "Chrome" if browser == "chrome" else "Edge" if browser == "edge" else browser
            where = step.get("profileName") or step.get("profile") or "프로필 지정 없이"
            return f"주소 열기 ({label} — {where})"
        return "주소 열기"
    if stype == "focus_window":
        return "창 앞으로"
    if stype == "screen_click":
        return "화면 클릭"
    if stype == "mouse_scroll":
        return "마우스 스크롤"
    if stype == "type_text":
        return "글자 입력"
    if stype == "key_press":
        return "키 입력 " + str(step.get("keys") or "")
    if stype == "wait":
        return f"{int(step.get('ms') or 0) / 1000:g}초 기다리기"
    if stype == "pause":
        return "직접 조작 기다리기"
    if stype == "launch_app":
        return "프로그램 실행"
    if stype == "download_url":
        return "파일 내려받기"
    return stype or "단계"


def _step_number(value: Any) -> int | None:
    """화면에서 온 '몇 번' 값을 숫자로 바꾼다. 비어 있으면 None."""
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def build_scope(
    task: dict,
    start_step: Any = None,
    end_step: Any = None,
    single_step: Any = None,
) -> tuple[dict | None, str]:
    """'몇 번 단계부터' / '한 단계만' 실행 범위를 검사한다.

    번호는 작업에 담긴 단계 목록의 순서(1부터) 그대로다. 꺼 둔 단계도 번호는 차지한다.
    돌려주는 값은 (scope, "") 또는 (None, 사용자에게 보여 줄 안내).
    scope 는 {"mode": "single"|"range", "start": n, "end": m}.
    """
    steps = task.get("steps") or []
    total = len(steps)
    if not total:
        return None, "이 작업에는 단계가 없습니다. 단계를 먼저 추가해 주세요."

    single_given = _step_number(single_step) is not None or single_step not in (None, "")
    start_given = _step_number(start_step) is not None or start_step not in (None, "")
    end_given = _step_number(end_step) is not None or end_step not in (None, "")

    if single_given and (start_given or end_given):
        return None, "'이 단계만'과 '여기서부터'는 함께 고를 수 없습니다. 하나만 골라 주세요."
    if not single_given and not start_given:
        if end_given:
            return None, "끝 단계만 따로 고를 수 없습니다. 시작할 단계를 함께 골라 주세요."
        return None, ""  # 전체 실행 — 예전과 똑같이 동작한다.

    range_error = f"이 작업은 {total}단계까지 있습니다. 1~{total} 사이에서 골라 주세요."

    if single_given:
        start = _step_number(single_step)
        if start is None or start < 1 or start > total:
            return None, range_error
        if steps[start - 1].get("enabled") is False:
            return None, (
                f"{start}번 단계는 꺼져(⏸) 있습니다. 단계를 켜거나 다른 단계를 골라 주세요."
            )
        return {"mode": "single", "start": start, "end": start}, ""

    start = _step_number(start_step)
    if start is None or start < 1 or start > total:
        return None, range_error
    end = _step_number(end_step) if end_given else total
    if end is None or end < 1 or end > total:
        return None, range_error
    if end < start:
        return None, f"끝 단계({end}번)가 시작 단계({start}번)보다 앞에 있습니다. 다시 골라 주세요."
    if steps[start - 1].get("enabled") is False:
        return None, (
            f"{start}번 단계는 꺼져(⏸) 있습니다. 단계를 켜거나 다른 단계부터 실행해 주세요."
        )
    if not any(step.get("enabled") is not False for step in steps[start - 1 : end]):
        return None, f"{start}~{end}번 단계가 모두 꺼져 있어 실행할 단계가 없습니다."
    if start == end:
        return {"mode": "single", "start": start, "end": end}, ""
    return {"mode": "range", "start": start, "end": end}, ""


def scope_text(scope: dict | None, task: dict | None = None) -> str:
    """'3번 단계부터 끝까지'처럼 실행 범위를 사람이 읽는 말로."""
    if not scope:
        return ""
    start = int(scope.get("start") or 1)
    end = int(scope.get("end") or start)
    total = len((task or {}).get("steps") or [])
    if scope.get("mode") == "single" or start == end:
        return f"{start}번 단계만"
    if total and end >= total:
        return f"{start}번 단계부터 끝까지"
    return f"{start}~{end}번 단계"


class Engine:
    def __init__(
        self,
        store: Store,
        backend: osauto.Backend | None = None,
        secrets: SecretStore | None = None,
    ) -> None:
        self.store = store
        self.backend = backend or osauto.backend()
        self.secrets = secrets or SecretStore()
        self.q: queue.Queue = queue.Queue()
        self.pending: set[str] = set()
        self.pending_lock = threading.Lock()
        self.current: dict | None = None
        self.current_logs: list[dict] = []
        self.pause_state: dict = {"active": False}
        self.stop_run = threading.Event()
        self.continue_event = threading.Event()
        self.stopping = threading.Event()
        self.notify = None  # main 이 트레이 알림 함수를 넣어 준다.
        self.worker = threading.Thread(target=self._loop, name="runner", daemon=True)
        self.scheduler = threading.Thread(target=self._schedule_loop, name="scheduler", daemon=True)
        self._saved_downloads: list[str] = []

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self.worker.start()
        self.scheduler.start()
        LOG.info("engine started (backend=%s)", getattr(self.backend, "name", "?"))

    def shutdown(self) -> None:
        self.stopping.set()
        self.stop_run.set()
        self.continue_event.set()

    def busy_reason(self) -> str | None:
        if self.pause_state.get("active"):
            return "일시정지 — [계속하기]를 기다리는 중"
        if self.current:
            return f"'{self.current.get('name')}' 실행 중"
        return None

    # ------------------------------------------------------------------ queue
    def submit_run(
        self,
        task_id: str,
        trigger: str = "manual",
        slot: str | None = None,
        scope: dict | None = None,
    ) -> tuple[bool, str]:
        """실행을 큐에 넣는다.

        scope 를 주면 그 범위만 실행한다. 주지 않으면 예전처럼 모든 단계를 실행한다.
        예약 실행은 scope 없이 부르므로 지금과 똑같이 동작한다.
        """
        with self.pending_lock:
            if task_id in self.pending:
                return False, "이미 실행 대기 중입니다."
            if self.current and self.current.get("taskId") == task_id:
                return False, "지금 실행 중입니다."
            self.pending.add(task_id)
        self.q.put(
            ("run", {"task_id": task_id, "trigger": trigger, "slot": slot, "scope": scope or None})
        )
        return True, ""

    def stop_current(self) -> bool:
        if self.current:
            self.stop_run.set()
            self.continue_event.set()
            return True
        return False

    def continue_pause(self) -> bool:
        if self.pause_state.get("active"):
            self.continue_event.set()
            return True
        return False

    # ------------------------------------------------------------------ worker
    def _loop(self) -> None:
        while not self.stopping.is_set():
            try:
                kind, payload = self.q.get(timeout=0.4)
            except queue.Empty:
                continue
            if kind != "run":
                continue
            try:
                self._do_run(payload)
            except Exception as exc:  # noqa: BLE001
                LOG.exception("run crashed")
                self._finish_failed_run(payload, exc)

    def _schedule_loop(self) -> None:
        while not self.stopping.wait(5.0):
            try:
                self._tick()
            except Exception:  # noqa: BLE001
                LOG.exception("schedule tick failed")

    def _tick(self) -> None:
        moment = now()
        grace = int(self.store.settings.get("graceMinutes") or 15)
        for task in self.store.tasks():
            if not task.get("enabled", True):
                continue
            due, slot = sched.is_due(task.get("schedule"), moment, task.get("lastSlot"), grace)
            if not due:
                continue
            with self.pending_lock:
                if task["id"] in self.pending:
                    continue
            ok, _message = self.submit_run(task["id"], trigger="schedule", slot=slot)
            if ok:
                LOG.info("scheduled run queued: %s (%s)", task.get("name"), slot)

    # ------------------------------------------------------------------ run
    def _progress(self, message: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        LOG.info("[run] %s", message)
        if self.current is not None:
            self.current["progress"] = message
            self.current_logs.append({"t": stamp, "m": message})
            if len(self.current_logs) > 150:
                del self.current_logs[: len(self.current_logs) - 150]

    def _notify(self, title: str, message: str) -> None:
        callback = self.notify
        if callback is None:
            return
        try:
            callback(title, message)
        except Exception:  # noqa: BLE001
            pass

    def _do_run(self, payload: dict) -> None:
        task_id = payload.get("task_id")
        trigger = payload.get("trigger") or "manual"
        slot = payload.get("slot")
        scope = payload.get("scope") or None
        task = self.store.get(task_id)
        with self.pending_lock:
            self.pending.discard(task_id)
        if not task:
            return
        started = time.time()
        self.stop_run.clear()
        self.continue_event.clear()
        self.current_logs = []
        self._saved_downloads = []
        self.pause_state = {"active": False}
        scope_label = scope_text(scope, task)
        all_steps = task.get("steps") or []
        if scope:
            total = len(
                [
                    step
                    for n, step in enumerate(all_steps, 1)
                    if int(scope["start"]) <= n <= int(scope["end"]) and step.get("enabled") is not False
                ]
            )
        else:
            total = len([step for step in all_steps if step.get("enabled") is not False])
        self.current = {
            "taskId": task_id,
            "name": task.get("name"),
            "trigger": trigger,
            "startedAt": iso(),
            "progress": "준비 중…",
            "stepIndex": 0,
            "total": total,
            "scope": scope,
            "scopeText": scope_label,
        }
        how = "예약" if trigger == "schedule" else "수동"
        if scope_label:
            how += f" · {scope_label}"
        self._progress(f"'{task.get('name')}' 실행 시작 ({how})")
        result: dict
        try:
            result = self._run_steps(task, scope)
        except Exception as exc:  # noqa: BLE001
            LOG.exception("run failed")
            result = {
                "status": "error",
                "message": f"실행 실패: {exc}",
                "detail": traceback.format_exc()[-3000:],
            }
        duration = time.time() - started
        downloads = list(self._saved_downloads)
        detail = result.get("detail") or ""
        if downloads:
            detail = (detail + "\n\n저장된 파일:\n" + "\n".join(downloads)).strip()
        record = {
            "at": iso(),
            "status": result["status"],
            "message": mask_text(result.get("message") or "", 500),
            "detail": mask_text(detail, 4000),
            "durationSec": round(duration, 1),
            "durationText": human_duration(duration),
            "trigger": trigger,
            "scope": scope,
            "scopeText": scope_label,
            "logs": self.current_logs[-40:],
        }
        patch: dict[str, Any] = {"lastRun": record}
        if slot:
            patch["lastSlot"] = slot
        self.store.patch(task_id, patch)
        row = summarize_run(task, result["status"], record["message"], duration, trigger)
        row["durationText"] = record["durationText"]
        if scope_label:
            row["scopeText"] = scope_label
        self.store.record_run(row)
        if result["status"] != "success":
            self._notify("자동화 실패", f"{task.get('name')}: {record['message']}")
        self.pause_state = {"active": False}
        self.current = None
        LOG.info("run finished: %s -> %s (%.1fs)", task.get("name"), result["status"], duration)

    def _finish_failed_run(self, payload: dict, exc: Exception) -> None:
        task = self.store.get(payload.get("task_id"))
        if task:
            self.store.record_run(summarize_run(task, "error", f"내부 오류: {exc}", 0.0, "manual"))
        self.pause_state = {"active": False}
        self.current = None

    def _run_steps(self, task: dict, scope: dict | None = None) -> dict:
        all_steps = task.get("steps") or []
        total_steps = len(all_steps)
        if not all_steps:
            return {
                "status": "error",
                "message": "실행할 단계가 없습니다. 작업을 열어 단계를 추가해 주세요.",
            }
        first = last = 0
        if scope:
            # 번호는 작업의 단계 목록 그대로 — 꺼 둔 단계도 번호를 차지한다.
            first = max(1, int(scope.get("start") or 1))
            last = min(total_steps, int(scope.get("end") or total_steps))
            window = [(n, step) for n, step in enumerate(all_steps, 1) if first <= n <= last]
            steps = [(n, step) for n, step in window if step.get("enabled") is not False]
            if not steps:
                return {
                    "status": "error",
                    "message": f"{first}~{last}번 단계가 모두 꺼져 있어 실행할 단계가 없습니다.",
                }
            skipped = len(window) - len(steps)
            if skipped:
                self._progress(f"끈 단계 {skipped}개는 건너뜁니다.")
            if scope.get("mode") == "single":
                self._progress(f"{first}번 단계 하나만 실행합니다.")
            elif last >= total_steps:
                self._progress(f"{first}번 단계부터 끝까지 실행합니다 ({len(steps)}개 단계).")
            else:
                self._progress(f"{first}~{last}번 단계를 실행합니다 ({len(steps)}개 단계).")
        else:
            steps = [(n, step) for n, step in enumerate(all_steps, 1) if step.get("enabled") is not False]
            skipped = total_steps - len(steps)
            if skipped:
                self._progress(f"끈 단계 {skipped}개는 건너뜁니다.")
        if not steps:
            return {
                "status": "error",
                "message": "켜져 있는 단계가 없습니다. 단계를 켜고 다시 실행해 주세요.",
            }
        # 전체 실행은 지금까지처럼 1..N 으로 세고, 부분 실행은 작업의 실제 단계 번호로 보여 준다.
        display_total = total_steps if scope else len(steps)
        deadline = time.time() + max(10, int(task.get("timeoutSeconds") or 600))
        for position, (number, step) in enumerate(steps, 1):
            index = number if scope else position
            if self.stop_run.is_set():
                return {"status": "stopped", "message": "사용자가 실행을 중지했습니다."}
            if time.time() > deadline:
                return {
                    "status": "error",
                    "message": f"제한 시간({int(task.get('timeoutSeconds') or 600)}초)을 넘었습니다. "
                    f"{index}번째 단계에서 멈췄습니다.",
                }
            if self.current is not None:
                self.current["stepIndex"] = index
                self.current["total"] = display_total
            label = step.get("description") or _step_label(step)
            self._progress(f"[{index}/{display_total}] {label}")
            try:
                self._apply(step, index, display_total, task)
            except RunStopped:
                return {"status": "stopped", "message": "사용자가 실행을 중지했습니다."}
            except StepError as exc:
                return {
                    "status": "error",
                    "message": f"{index}번째 단계 실패: {mask_text(str(exc), 300)}",
                    "detail": f"단계: {step}\n\n{traceback.format_exc()[-2000:]}",
                }
            except Exception as exc:  # noqa: BLE001
                first_line = str(exc).splitlines()[0] if str(exc) else "단계 실행 오류"
                return {
                    "status": "error",
                    "message": f"{index}번째 단계 실패: {mask_text(first_line, 300)}",
                    "detail": f"단계: {step}\n\n{traceback.format_exc()[-2000:]}",
                }
            pause_after = int(step.get("pauseAfterMs") or 0)
            if pause_after:
                try:
                    self._sleep(min(5.0, pause_after / 1000.0))
                except RunStopped:
                    return {"status": "stopped", "message": "사용자가 실행을 중지했습니다."}
        self._progress("모든 단계를 마쳤습니다.")
        if scope:
            if scope.get("mode") == "single":
                message = f"{first}번 단계 하나만 실행했습니다."
            elif last >= total_steps:
                message = f"{first}번 단계부터 끝까지 {len(steps)}개 단계를 실행했습니다."
            else:
                message = f"{first}~{last}번 단계 {len(steps)}개를 실행했습니다."
        else:
            message = f"{len(steps)}개 단계를 실행했습니다."
        return {
            "status": "success",
            "message": message,
            "detail": f"저장된 파일: {len(self._saved_downloads)}개",
        }

    # ------------------------------------------------------------------ steps
    def _sleep(self, seconds: float) -> None:
        end = time.time() + max(0.0, seconds)
        while time.time() < end:
            if self.stop_run.is_set():
                raise RunStopped()
            time.sleep(min(0.2, max(0.0, end - time.time())))

    def _apply(self, step: dict, index: int, total: int, task: dict) -> None:
        stype = step.get("type")

        if stype == "open_url":
            url = str(step.get("url") or "").strip()
            if not url:
                raise StepError("열 주소가 비어 있습니다. 단계에서 주소를 적어 주세요.")
            if not url.lower().startswith(("http://", "https://", "file://")):
                raise StepError("주소는 http:// 또는 https:// 로 시작해야 합니다: " + url)
            result = self.backend.open_url(
                url,
                str(step.get("browser") or "auto"),
                str(step.get("profile") or ""),
                str(step.get("profileName") or ""),
            )
            self._progress("🌐 " + (result.get("message") or "주소를 열었습니다.") + " " + mask_text(url, 120))
            return

        if stype == "focus_window":
            query = str(step.get("window") or "").strip()
            if not query:
                raise StepError("앞으로 가져올 창 이름이 비어 있습니다. [창 목록]에서 고르거나 제목 일부를 적어 주세요.")
            result = self.backend.focus_window(query, bool(step.get("maximize", True)))
            message = result.get("message") or "창을 앞으로 가져왔습니다."
            if not result.get("ok", True):
                raise StepError(message)
            self._progress("🪟 " + message)
            return

        if stype == "screen_click":
            x, y = int(step.get("x") or 0), int(step.get("y") or 0)
            if x == 0 and y == 0:
                raise StepError(
                    "클릭 위치가 아직 비어 있습니다. 이 단계의 [🎯 위치 찍기]를 눌러 저장해 주세요."
                )
            button = step.get("button") or "left"
            self.backend.screen_click(x, y, button)
            label = {"left": "왼쪽 클릭", "double": "더블클릭", "right": "오른쪽 클릭"}.get(button, "클릭")
            self._progress(f"🖱️ 화면 {label} ({x}, {y})")
            return

        if stype == "mouse_scroll":
            delta = int(step.get("delta") or -360)
            x, y = int(step.get("x") or 0), int(step.get("y") or 0)
            self.backend.scroll(delta, x=x, y=y)
            direction = "위로" if delta > 0 else "아래로"
            notches = max(1, round(abs(delta) / 120))
            self._progress(f"🎡 마우스 {direction} 스크롤 ({notches}칸)")
            return

        if stype == "type_text":
            secret_ref = str(step.get("secretRef") or "").strip()
            if secret_ref:
                value = self.secrets.read(secret_ref)
            else:
                value = str(step.get("text") or "")
            if not value:
                if secret_ref:
                    raise StepError(f"비밀번호 보관함의 '{secret_ref}' 값이 비어 있습니다. 설정에서 먼저 등록해 주세요.")
                raise StepError("입력할 글자가 비어 있습니다.")
            method = step.get("method") or "paste"
            if method == "type":
                self.backend.type_text(value, int(step.get("intervalMs") or 12))
            else:
                try:
                    self.backend.paste_text(value)
                except Exception as exc:  # noqa: BLE001 - 붙여넣기가 막히면 한 글자씩
                    LOG.warning("paste failed, falling back to typing: %s", exc)
                    self.backend.type_text(value, int(step.get("intervalMs") or 12))
            if secret_ref:
                self._progress(f"⌨️ 비밀번호 입력(가림) · {secret_ref} · {len(value)}자")
            else:
                self._progress(f"⌨️ 글자 입력 {len(value)}자")
            return

        if stype == "key_press":
            keys = str(step.get("keys") or "").strip()
            if not keys:
                raise StepError("누를 키가 비어 있습니다.")
            self.backend.press_keys(keys)
            self._progress(f"⌨️ 키 입력: {keys}")
            return

        if stype == "wait":
            seconds = max(0, int(step.get("ms") or 0)) / 1000.0
            self._progress(f"⏳ {seconds:g}초 기다리는 중")
            self._sleep(seconds)
            return

        if stype == "pause":
            message = str(step.get("message") or "").strip() or (
                "직접 해야 하는 일을 마친 뒤 [계속하기]를 눌러 주세요."
            )
            timeout_sec = int(step.get("timeoutSec") or 600)
            self._wait_for_continue(message, timeout_sec, index, total, task)
            return

        if stype == "launch_app":
            result = self.backend.launch_app(
                step.get("path") or "",
                step.get("args") or "",
                step.get("cwd") or "",
                bool(step.get("wait")),
                int(step.get("waitSeconds") or 20),
            )
            self._progress("🖥 " + (result.get("message") or "프로그램을 실행했습니다."))
            return

        if stype == "download_url":
            path = self._download_url(task, step)
            self._progress(f"💾 파일 저장: {path}")
            return

        raise StepError(f"알 수 없는 단계입니다: {stype}")

    def _wait_for_continue(self, message: str, timeout_sec: int, index: int, total: int, task: dict) -> None:
        self.continue_event.clear()
        dialog_title = "WonyAutoRunner — 계속하기"
        self.pause_state = {
            "active": True,
            "message": message,
            "taskId": task.get("id"),
            "taskName": task.get("name"),
            "stepIndex": index,
            "total": total,
            "timeoutSec": timeout_sec,
            "startedAt": iso(),
        }
        self._progress("⏸ " + message)
        self._notify("잠깐 멈췄습니다", message)
        try:
            self.backend.beep()
        except Exception:  # noqa: BLE001
            pass

        dialog_thread: threading.Thread | None = None

        def show_dialog() -> None:
            try:
                if self.backend.continue_dialog(message, dialog_title):
                    self.continue_event.set()
            except Exception:  # noqa: BLE001
                pass

        if getattr(self.backend, "supports_dialog", False):
            dialog_thread = threading.Thread(target=show_dialog, name="continue-dialog", daemon=True)
            dialog_thread.start()

        started = time.time()
        try:
            while True:
                if self.stop_run.is_set():
                    raise RunStopped()
                if self.continue_event.wait(0.3):
                    break
                elapsed = time.time() - started
                if elapsed > timeout_sec:
                    raise StepError(
                        f"{timeout_sec // 60}분 동안 [계속하기]를 누르지 않아 멈췄습니다. "
                        "다시 실행하거나 대기 시간을 늘려 주세요."
                    )
                remaining = max(0, int(timeout_sec - elapsed))
                self.pause_state["remainingSec"] = remaining
        finally:
            if dialog_thread is not None:
                try:
                    self.backend.close_continue_dialog(dialog_title)
                except Exception:  # noqa: BLE001
                    pass
            self.pause_state = {"active": False}
            self.continue_event.clear()
        self._progress("▶ 계속 진행합니다.")

    # ------------------------------------------------------------------ downloads
    def download_dir_for(self, task: dict, create: bool = True) -> Path:
        folder = default_download_root() / safe_name(task.get("name") or "작업")
        if create:
            folder.mkdir(parents=True, exist_ok=True)
        return folder

    def _unique_download_path(self, folder: Path, filename: str) -> Path:
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        name = Path(clean_filename(filename)).name
        candidate = folder / f"{stamp}_{name}"
        index = 2
        while candidate.exists():
            candidate = folder / f"{stamp}_{Path(name).stem}_{index}{Path(name).suffix}"
            index += 1
        return candidate

    def _download_url(self, task: dict, step: dict) -> Path:
        url = str(step.get("url") or "").strip()
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            raise StepError("다운로드 주소가 http/https 가 아닙니다: " + (url or "(비어 있음)"))
        folder = Path(str(step.get("dir")).expanduser()) if step.get("dir") else self.download_dir_for(task)
        folder.mkdir(parents=True, exist_ok=True)
        filename = str(step.get("filename") or "").strip() or osauto.default_download_name(url)
        target = self._unique_download_path(folder, filename)
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 WonyAutoRunner/3.0"})
        with urllib.request.urlopen(request, timeout=120) as response, target.open("wb") as fp:
            while True:
                chunk = response.read(1024 * 256)
                if not chunk:
                    break
                fp.write(chunk)
        self._saved_downloads.append(str(target))
        return target


def engine_info(engine: Engine) -> dict:
    return {
        "busy": engine.busy_reason(),
        "current": engine.current,
        "currentLogs": engine.current_logs[-25:],
        "pause": engine.pause_state,
        "backend": getattr(engine.backend, "name", ""),
        "app": APP_NAME,
    }
