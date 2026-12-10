"""브라우저 자동화 엔진.

- 단일 작업 스레드(BrowserWorker)에서 Playwright를 순서대로 실행한다.
- 작업 실행 / 로그인용 브라우저 / 동작 녹화가 같은 스레드를 공유하므로
  영구 프로필(browser-profile)이 동시에 열리는 일이 없다.
- iframe(은행 사이트) 안의 요소도 녹화·재생하고, 다운로드(엑셀 등)는
  지정 폴더에 날짜+원본 파일명으로 저장하며, 은행 로그인 대기 단계를 지원한다.
"""

from __future__ import annotations

import json
import queue
import re
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import schedule as sched
from .paths import (
    IS_WINDOWS,
    data_dir,
    default_download_root,
    profile_dir,
    resource,
    runs_dir,
    safe_name,
)
from .store import Store, normalize_steps, summarize_run
from .util import LOG, human_duration, iso, mask_text, now

PROBE_JS = r"""
() => {
  const out = { url: location.href, title: document.title };
  const safe = (v) => { try { return JSON.parse(JSON.stringify(v)); } catch (e) { return String(v); } };
  try {
    if (window._KAKAO_BACKUP_RESULT) out.kakao = safe(window._KAKAO_BACKUP_RESULT);
    if (window._AUTO_RUNNER_DONE !== undefined) out.autoDone = safe(window._AUTO_RUNNER_DONE);
    if (window._WONY_RESULT !== undefined) out.wony = safe(window._WONY_RESULT);
    const st = document.querySelector('#kakao_backup_progress_ui #kb_state');
    if (st) out.uiState = (st.textContent || '').trim();
    const lt = document.querySelector('#kakao_backup_progress_ui #kb_latest');
    if (lt) out.uiLatest = (lt.textContent || '').trim();
    const logs = document.querySelector('#kakao_backup_progress_ui #kb_logs');
    if (logs) out.uiLogs = Array.from(logs.children).slice(-5).map(n => (n.textContent || '').trim());
  } catch (e) { out.probeError = String(e); }
  return out;
}
"""

LOGIN_HINTS = ("로그인이 필요", "로그인 후 이용", "다시 로그인", "세션이 만료", "로그인해 주세요", "Please sign in")
LOGIN_URL_HINTS = ("login", "signin", "nid.naver.com", "accounts.google", "auth.", "cert.", "공인인증")
UI_STATE_MAP = {"완료": "success", "확인 필요": "warning", "오류": "error", "중지됨": "stopped"}

LOGIN_BANNER_JS = r"""
(msg) => {
  let el = document.getElementById('__wony_login_banner__');
  if (!el) {
    el = document.createElement('div');
    el.id = '__wony_login_banner__';
    el.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#f59e0b;color:#111;'
      + 'padding:12px 18px;font:600 14px/1.5 "Malgun Gothic",system-ui,sans-serif;text-align:center;'
      + 'box-shadow:0 2px 12px rgba(0,0,0,.25)';
    (document.body || document.documentElement).appendChild(el);
  }
  el.textContent = msg;
}
"""

LOGIN_BANNER_REMOVE_JS = r"""
() => {
  const el = document.getElementById('__wony_login_banner__');
  if (el) el.remove();
}
"""


def strip_js_prefix(code: str) -> str:
    text = (code or "").strip()
    if text.lower().startswith("javascript:"):
        text = text[11:]
    text = text.strip()
    while text.startswith("void 0"):
        text = text[len("void 0"):].lstrip("; ").strip()
    return text


def looks_like_bookmarklet(code: str) -> bool:
    return bool(re.search(r"javascript:", code or "", re.I))


FUNCTION_START = re.compile(r"^\s*(async\s+)?(\([^()]*\)|[A-Za-z_$][\w$]*)\s*=>")
FUNCTION_DECL = re.compile(r"^\s*(async\s+)?function\b")


def _looks_like_function(code: str) -> bool:
    """코드 자체가 함수/화살표 함수면 Playwright가 그대로 호출하도록 둔다."""
    return bool(FUNCTION_START.match(code) or FUNCTION_DECL.match(code))


def clean_filename(name: str) -> str:
    cleaned = "".join("_" if ch in '\\/:*?"<>|' else ch for ch in (name or "")).strip().strip(".")
    return cleaned[:140] or "download"


def frame_url_matches(target: str, current: str) -> bool:
    if not target or not current:
        return False
    if target == current:
        return True
    try:
        a, b = urlparse(target), urlparse(current)
        if a.netloc and a.netloc == b.netloc and a.path and a.path == b.path:
            return True
    except ValueError:
        pass
    return False


class Engine:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.q: queue.Queue = queue.Queue()
        self.pending: set[str] = set()
        self.pending_lock = threading.Lock()
        self.current: dict | None = None
        self.current_logs: list[dict] = []
        self.stop_run = threading.Event()
        self.login_wait_skip = threading.Event()
        self.login_state: dict = {"active": False}
        self.login_stop = threading.Event()
        self.record_state: dict = {"status": "idle", "steps": [], "count": 0}
        self.record_stop = threading.Event()
        self.browser_info: dict = {"channel": None, "available": None, "error": None, "checkedAt": None}
        self.stopping = threading.Event()
        self.worker = threading.Thread(target=self._loop, name="browser-worker", daemon=True)
        self.scheduler = threading.Thread(target=self._schedule_loop, name="scheduler", daemon=True)
        # 실행 중 다운로드 수집
        self._pending_downloads: list = []
        self._saved_downloads: list[str] = []
        self._download_dir: Path | None = None
        self._attached_pages: set[int] = set()

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self.worker.start()
        self.scheduler.start()
        LOG.info("engine started (data=%s)", data_dir())

    def shutdown(self) -> None:
        self.stopping.set()
        self.stop_run.set()
        self.login_stop.set()
        self.record_stop.set()
        self.login_wait_skip.set()

    def busy_reason(self) -> str | None:
        if self.current:
            return f"'{self.current.get('name')}' 실행 중"
        if self.login_state.get("active"):
            return "로그인용 브라우저 사용 중"
        if self.record_state.get("status") in ("starting", "recording"):
            return "동작 녹화 중"
        return None

    # ------------------------------------------------------------------ queue
    def submit_run(self, task_id: str, trigger: str = "manual", slot: str | None = None) -> tuple[bool, str]:
        with self.pending_lock:
            if task_id in self.pending:
                return False, "이미 실행 대기 중입니다."
            self.pending.add(task_id)
        self.q.put(("run", {"task_id": task_id, "trigger": trigger, "slot": slot}))
        return True, ""

    def start_recording(self, url: str, name: str = "") -> tuple[bool, str]:
        reason = self.busy_reason()
        if reason:
            return False, f"지금은 {reason}이라 녹화를 시작할 수 없습니다."
        self.record_state = {
            "status": "starting",
            "url": url,
            "name": name,
            "steps": [],
            "count": 0,
            "startedAt": iso(),
            "endedAt": None,
            "message": "브라우저를 여는 중입니다.",
        }
        self.record_stop.clear()
        self.q.put(("record", {"url": url, "name": name}))
        return True, ""

    def cancel_recording(self) -> None:
        self.record_stop.set()

    def open_login(self, url: str) -> tuple[bool, str]:
        reason = self.busy_reason()
        if reason:
            return False, f"지금은 {reason}이라 로그인 창을 열 수 없습니다."
        self.login_stop.clear()
        self.login_state = {
            "active": True,
            "url": url,
            "startedAt": iso(),
            "closedAt": None,
            "message": "브라우저에서 로그인한 뒤 창을 닫으면 세션이 저장됩니다.",
        }
        self.q.put(("login", {"url": url}))
        return True, ""

    def close_login(self) -> None:
        self.login_stop.set()

    def stop_current(self) -> bool:
        if self.current:
            self.stop_run.set()
            return True
        return False

    # ------------------------------------------------------------------ worker loop
    def _loop(self) -> None:
        while not self.stopping.is_set():
            try:
                kind, payload = self.q.get(timeout=0.4)
            except queue.Empty:
                continue
            try:
                if kind == "run":
                    self._do_run(payload)
                elif kind == "login":
                    self._do_login(payload)
                elif kind == "record":
                    self._do_record(payload)
            except Exception as exc:  # noqa: BLE001
                LOG.exception("job %s failed", kind)
                if kind == "run":
                    self._finish_failed_run(payload, exc)
                elif kind == "record":
                    self.record_state = {
                        "status": "error",
                        "steps": [],
                        "count": 0,
                        "message": f"녹화 중 오류: {exc}",
                        "endedAt": iso(),
                    }
                elif kind == "login":
                    self.login_state = {
                        "active": False,
                        "closedAt": iso(),
                        "message": f"로그인 창 오류: {exc}",
                    }
            finally:
                if kind == "run":
                    with self.pending_lock:
                        self.pending.discard(payload.get("task_id"))
                self.q.task_done()

    # ------------------------------------------------------------------ scheduler
    def _schedule_loop(self) -> None:
        time.sleep(2.0)
        while not self.stopping.is_set():
            try:
                self._tick()
            except Exception:  # noqa: BLE001
                LOG.exception("scheduler tick failed")
            for _ in range(30):
                if self.stopping.is_set():
                    return
                time.sleep(0.5)

    def _tick(self) -> None:
        settings = self.store.settings
        grace = int(settings.get("graceMinutes", 15))
        moment = now()
        for task in self.store.tasks():
            if not task.get("enabled"):
                continue
            schedule = task.get("schedule") or {}
            if schedule.get("type", "manual") == "manual":
                continue
            due, key = sched.is_due(schedule, moment, task.get("lastSlot"), grace)
            if not due or not key:
                continue
            reason = self.busy_reason()
            if reason or not self.q.empty():
                LOG.warning("예약 건너뜀(바쁨): %s / %s", task.get("name"), reason)
                self.store.patch(task["id"], {"lastSlot": key})
                self.store.record_run(
                    summarize_run(task, "warning", f"다른 작업이 실행 중이라 예약을 건너뛰었습니다({reason}).", 0.0, "schedule")
                )
                continue
            self.store.patch(task["id"], {"lastSlot": key})
            ok, why = self.submit_run(task["id"], trigger="schedule", slot=key)
            LOG.info("예약 실행: %s (%s) ok=%s %s", task.get("name"), key, ok, why)

    # ------------------------------------------------------------------ helpers
    def _channel_candidates(self) -> list[str | None]:
        pref = (self.store.settings.get("browserChannel") or "auto").strip()
        if pref in ("msedge", "chrome"):
            rest = "chrome" if pref == "msedge" else "msedge"
            return [pref, rest, None]
        if IS_WINDOWS:
            return ["msedge", "chrome", None]
        return [None, "chrome", "msedge"]

    def _launch(self, pw, task: dict, headless: bool):
        profile = profile_dir()
        args = [
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-session-crashed-bubble",
            "--hide-crash-restore-bubble",
            "--disable-features=Translate,MediaRouter",
        ]
        if not headless:
            args.append("--start-maximized")
        kwargs: dict[str, Any] = dict(
            user_data_dir=str(profile),
            headless=headless,
            accept_downloads=True,
            args=args,
            no_viewport=True,
            timeout=90_000,
        )
        errors: list[str] = []
        for channel in self._channel_candidates():
            attempt = dict(kwargs)
            if channel:
                attempt["channel"] = channel
            try:
                context = pw.chromium.launch_persistent_context(**attempt)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{channel or '내장 Chromium'}: {mask_text(str(exc), 240)}")
                continue
            self.browser_info = {
                "channel": channel or "chromium",
                "available": True,
                "error": None,
                "checkedAt": iso(),
            }
            LOG.info("browser launched: %s headless=%s", channel or "chromium", headless)
            return context
        self.browser_info = {
            "channel": None,
            "available": False,
            "error": " / ".join(errors)[-800:],
            "checkedAt": iso(),
        }
        raise RuntimeError(
            "브라우저를 실행하지 못했습니다. Microsoft Edge 또는 Google Chrome이 설치되어 있는지 확인해 주세요.\n"
            + "\n".join(errors)
        )

    def download_dir_for(self, task: dict, create: bool = True) -> Path:
        custom = (task.get("downloadDir") or "").strip()
        settings = self.store.settings
        if custom:
            path = Path(custom).expanduser()
        else:
            base = (settings.get("defaultDownloadDir") or "").strip()
            root = Path(base).expanduser() if base else default_download_root()
            path = root / safe_name(task.get("name") or "작업")
        if create:
            path.mkdir(parents=True, exist_ok=True)
        return path

    def _active_page(self, context):
        page = None
        for candidate in context.pages:
            if candidate.url in ("about:blank", ""):
                page = candidate
                break
        if page is None:
            page = context.pages[0] if context.pages else context.new_page()
        return page

    def _progress(self, message: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        LOG.info("[run] %s", message)
        if self.current is not None:
            self.current["progress"] = message
            self.current_logs.append({"t": stamp, "m": message})
            if len(self.current_logs) > 150:
                del self.current_logs[: len(self.current_logs) - 150]

    # ------------------------------------------------------------------ task run
    def _do_run(self, payload: dict) -> None:
        task_id = payload.get("task_id")
        trigger = payload.get("trigger") or "manual"
        slot = payload.get("slot")
        task = self.store.get(task_id)
        if not task:
            return
        started = time.time()
        self.stop_run.clear()
        self.login_wait_skip.clear()
        self.current_logs = []
        self._pending_downloads = []
        self._saved_downloads = []
        self._attached_pages = set()
        self._download_dir = self.download_dir_for(task)
        self.current = {
            "taskId": task_id,
            "name": task.get("name"),
            "trigger": trigger,
            "startedAt": iso(),
            "progress": "준비 중…",
            "downloads": 0,
        }
        self._progress(f"'{task.get('name')}' 실행 시작 ({'예약' if trigger == 'schedule' else '수동'})")
        result: dict
        try:
            result = self._execute(task)
        except Exception as exc:  # noqa: BLE001
            result = {
                "status": "error",
                "message": f"실행 실패: {exc}",
                "detail": traceback.format_exc()[-4000:],
            }
        duration = time.time() - started
        downloads = list(result.get("downloads") or [])
        if downloads:
            result["detail"] = ((result.get("detail") or "") + "\n\n저장된 파일:\n" + "\n".join(downloads)).strip()
        record = {
            "at": iso(),
            "status": result["status"],
            "message": mask_text(result.get("message") or "", 500),
            "detail": mask_text(result.get("detail") or "", 4000),
            "durationSec": round(duration, 1),
            "durationText": human_duration(duration),
            "trigger": trigger,
            "screenshot": result.get("screenshot"),
            "downloads": downloads,
            "logs": self.current_logs[-40:],
        }
        patch: dict[str, Any] = {"lastRun": record}
        if slot:
            patch["lastSlot"] = slot
        self.store.patch(task_id, patch)
        run_row = summarize_run(task, result["status"], record["message"], duration, trigger)
        run_row["detail"] = record["detail"]
        run_row["downloads"] = downloads
        run_row["screenshot"] = record.get("screenshot")
        self.store.record_run(run_row)
        self.current = None
        LOG.info("run finished: %s -> %s (%.1fs)", task.get("name"), result["status"], duration)

    def _finish_failed_run(self, payload: dict, exc: Exception) -> None:
        task = self.store.get(payload.get("task_id"))
        if task:
            self.store.record_run(summarize_run(task, "error", f"내부 오류: {exc}", 0.0, payload.get("trigger", "manual")))
        self.current = None

    # ------------------------------------------------------------------ execution
    def _needs_login_wait(self, task: dict) -> bool:
        if task.get("waitForLogin"):
            return True
        return any(isinstance(s, dict) and s.get("type") == "wait_for_login" for s in task.get("steps") or [])

    def _execute(self, task: dict) -> dict:
        from playwright.sync_api import sync_playwright

        headless = task.get("windowMode") == "background"
        if headless and self._needs_login_wait(task):
            headless = False
            self._progress("로그인 대기 단계가 있어 화면 표시 모드로 실행합니다.")
        self._progress(f"브라우저 준비 중 (프로필: {profile_dir()})")
        timeout_seconds = int(task.get("timeoutSeconds") or 600)
        deadline = time.time() + timeout_seconds

        with sync_playwright() as pw:
            context = self._launch(pw, task, headless=headless)
            try:
                context.set_default_timeout(30_000)
                context.set_default_navigation_timeout(60_000)
                page = self._active_page(context)
                pages: list[Any] = list(context.pages)

                def on_page(new_page):
                    pages.append(new_page)
                    self._progress(f"새 창/탭 열림: {mask_text(new_page.url, 120)}")

                context.on("page", on_page)
                self._attach_page(page)
                self._attached_pages.add(id(page))

                if task.get("mode") == "steps":
                    result = self._run_steps(context, page, task, deadline)
                else:
                    result = self._run_script(context, page, pages, task, deadline)

                self._pump(page, 1.5)
                self._drain_downloads()
                if self._saved_downloads:
                    result["downloads"] = list(self._saved_downloads)
                    result["message"] = (result.get("message") or "").strip() + f" · 파일 {len(self._saved_downloads)}개 저장"
                return result
            finally:
                try:
                    context.close()
                except Exception:  # noqa: BLE001
                    pass

    def _attach_page(self, page) -> None:
        self._attach_dialogs(page)
        self._attach_downloads(page)

    def _sync_pages(self, pages: list) -> None:
        """이벤트 핸들러 안에서는 Playwright 호출을 피하고, 루프에서 새 탭을 붙인다."""
        for candidate in list(pages):
            if id(candidate) in self._attached_pages:
                continue
            self._attached_pages.add(id(candidate))
            self._attach_page(candidate)

    def _attach_dialogs(self, page) -> None:
        def handler(dialog):
            message = ""
            try:
                message = dialog.message
            except Exception:  # noqa: BLE001
                pass
            self._progress(f"⚠️ 페이지 알림({dialog.type}): {mask_text(message, 200)} → 자동 확인")
            try:
                dialog.accept()
            except Exception:  # noqa: BLE001
                try:
                    dialog.dismiss()
                except Exception:  # noqa: BLE001
                    pass

        try:
            page.on("dialog", handler)
        except Exception:  # noqa: BLE001
            pass

    def _attach_downloads(self, page) -> None:
        def handler(download):
            try:
                name = download.suggested_filename
            except Exception:  # noqa: BLE001
                name = "download"
            self._progress(f"⬇️ 다운로드 감지: {name}")
            self._pending_downloads.append(download)

        try:
            page.on("download", handler)
        except Exception:  # noqa: BLE001
            pass

    def _unique_download_path(self, folder: Path, suggested: str) -> Path:
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        original = Path(clean_filename(suggested))
        candidate = folder / f"{stamp}_{original.name}"
        index = 2
        while candidate.exists():
            candidate = folder / f"{stamp}_{original.stem}_{index}{original.suffix}"
            index += 1
        return candidate

    def _drain_downloads(self) -> None:
        folder = self._download_dir
        if folder is None:
            return
        while self._pending_downloads:
            download = self._pending_downloads.pop(0)
            try:
                suggested = "download"
                try:
                    suggested = download.suggested_filename or suggested
                except Exception:  # noqa: BLE001
                    pass
                target = self._unique_download_path(folder, suggested)
                download.save_as(str(target))
                self._saved_downloads.append(str(target))
                if self.current is not None:
                    self.current["downloads"] = len(self._saved_downloads)
                self._progress(f"💾 파일 저장: {target}")
            except Exception as exc:  # noqa: BLE001
                self._progress(f"⚠️ 다운로드 저장 실패: {mask_text(str(exc), 200)}")

    # ------------------------------------------------------------------ frames
    def _step_frame(self, page, step: dict, timeout_ms: int = 15_000):
        """기록된 iframe 안의 프레임을 찾는다. 없으면 None."""
        frame_selector = (step.get("frameSelector") or "").strip()
        frame_url = (step.get("frameUrl") or "").strip()
        if not frame_selector and not frame_url:
            return page.main_frame
        deadline = time.time() + max(3.0, min(30.0, timeout_ms / 1000.0))
        while True:
            if frame_selector:
                try:
                    element = page.query_selector(frame_selector)
                    if element:
                        frame = element.content_frame()
                        if frame is not None:
                            return frame
                except Exception:  # noqa: BLE001
                    pass
            if frame_url:
                for frame in page.frames:
                    try:
                        if frame_url_matches(frame_url, frame.url):
                            return frame
                    except Exception:  # noqa: BLE001
                        continue
            if time.time() >= deadline:
                return None
            self._pump(page, 0.7)

    def _frame_or_fail(self, page, step: dict, timeout_ms: int = 15_000):
        needs_frame = bool(step.get("frameUrl") or step.get("frameSelector"))
        frame = self._step_frame(page, step, timeout_ms)
        if needs_frame and frame is None:
            raise RuntimeError(
                "iframe을 찾지 못했습니다. (기록 당시 주소: "
                + mask_text(step.get("frameUrl") or step.get("frameSelector") or "", 160)
                + ")"
            )
        return frame or page.main_frame

    def _goto(self, page, url: str) -> None:
        if not url:
            return
        self._progress(f"페이지 이동: {mask_text(url, 160)}")
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        except Exception as exc:  # noqa: BLE001
            if "download is starting" in str(exc).lower():
                return
            raise
        try:
            page.wait_for_load_state("domcontentloaded", timeout=20_000)
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------- script mode
    def _run_script(self, context, page, pages: list, task: dict, deadline: float) -> dict:
        url = task.get("startUrl") or ""
        if url:
            self._goto(page, url)
        else:
            self._progress("시작 URL이 없어 현재 페이지에서 실행합니다.")

        if task.get("waitForLogin"):
            waited_from = time.time()
            login_step = {
                "type": "wait_for_login",
                "url": task.get("loginUrl") or "",
                "selector": task.get("loginSelector") or "",
                "timeoutMs": int(task.get("loginTimeoutMin") or 10) * 60_000,
            }
            outcome = self._wait_for_login(context, page, task, login_step)
            deadline += time.time() - waited_from
            if outcome:
                return outcome

        wait_for = (task.get("waitFor") or "").strip()
        if wait_for:
            self._progress(f"완료 조건 대기: {mask_text(wait_for, 100)}")
            matched = self._wait_custom(context, pages, wait_for, deadline)
            self._drain_downloads()
            if not matched:
                shot = self._screenshot(page, task, "wait-timeout")
                return {
                    "status": "error",
                    "message": "완료 조건이 시간 안에 충족되지 않았습니다.",
                    "detail": f"조건: {wait_for}\n제한시간: {task.get('timeoutSeconds')}초",
                    "screenshot": shot,
                }
            return {
                "status": "success",
                "message": "완료 조건을 확인했습니다.",
                "detail": f"조건: {wait_for}",
            }

        code = strip_js_prefix(task.get("script") or "")
        if not code:
            self._pump(page, max(1, int(task.get("settleSeconds") or 15)))
            return {
                "status": "success",
                "message": "페이지를 열었습니다. (실행할 코드 없음)",
                "detail": f"최종 주소: {self._safe_url(page)}",
            }

        self._progress(f"자동화 코드 실행 (길이 {len(code)}자)")
        try:
            if _looks_like_function(code):
                # (…) => {…} / function(){…} 형태는 Playwright가 직접 호출한다
                page.evaluate(code)
            else:
                page.evaluate("() => {\n" + code + "\n}")
        except Exception as exc:  # noqa: BLE001
            message = str(exc).splitlines()[0] if str(exc) else "코드 실행 오류"
            shot = self._screenshot(page, task, "script-error")
            return {
                "status": "error",
                "message": f"코드 실행 중 오류: {mask_text(message, 300)}",
                "detail": traceback.format_exc()[-3000:],
                "screenshot": shot,
            }
        self._progress("코드 주입 완료 · 완료 신호를 기다립니다.")
        return self._wait_completion(context, page, pages, task, deadline)

    def _safe_url(self, page) -> str:
        try:
            return page.url
        except Exception:  # noqa: BLE001
            return ""

    def _pump(self, page, seconds: float = 1.2) -> None:
        try:
            if page and not page.is_closed():
                page.wait_for_timeout(int(seconds * 1000))
                return
        except Exception:  # noqa: BLE001
            pass
        time.sleep(seconds)

    def _probe_page(self, page) -> dict | None:
        try:
            if page.is_closed():
                return None
            return page.evaluate(PROBE_JS)
        except Exception:  # noqa: BLE001
            return None

    def _wait_completion(self, context, page, pages: list, task: dict, deadline: float) -> dict:
        settle = max(3, int(task.get("settleSeconds") or 20))
        started = time.time()
        last_text = ""
        saw_signal = False
        last_probe: dict | None = None

        while time.time() < deadline:
            if self.stop_run.is_set():
                return {"status": "stopped", "message": "사용자가 실행을 중지했습니다."}
            self._drain_downloads()
            self._sync_pages(pages)
            alive = [p for p in pages if not self._closed(p)]
            if not alive:
                return {"status": "stopped", "message": "브라우저 창이 닫혀 실행이 중단되었습니다."}
            for candidate in alive:
                info = self._probe_page(candidate)
                if not info:
                    continue
                last_probe = info
                verdict = self._interpret(info)
                if verdict:
                    saw_signal = True
                    status, message = verdict
                    detail = self._detail_from_probe(info)
                    if status in ("error", "warning"):
                        shot = self._screenshot(candidate, task, status)
                        return {"status": status, "message": message, "detail": detail, "screenshot": shot}
                    return {"status": status, "message": message, "detail": detail}
                text = info.get("uiLatest") or info.get("title") or ""
                if text and text != last_text:
                    last_text = text
                    self._progress(f"진행: {mask_text(text, 160)}")
                if info.get("uiState"):
                    saw_signal = True
            if not saw_signal and (time.time() - started) >= settle:
                self._progress("완료 신호가 없어 페이지 안정화 시점에 마칩니다.")
                return {
                    "status": "warning",
                    "message": "완료 신호를 확인하지 못했습니다. 화면에서 직접 결과를 확인해 주세요.",
                    "detail": self._detail_from_probe(last_probe or {}),
                }
            self._pump(alive[0], 1.5)

        if self._looks_like_login(page):
            return {
                "status": "login_required",
                "message": "로그인이 필요해 보입니다. [🔑 로그인용 브라우저 열기]로 로그인을 먼저 해 주세요.",
                "detail": f"현재 주소: {self._safe_url(page)}",
            }
        shot = self._screenshot(page, task, "timeout")
        detail = self._detail_from_probe(last_probe or {})
        return {
            "status": "error",
            "message": f"제한 시간({task.get('timeoutSeconds')}초) 안에 완료되지 않았습니다.",
            "detail": detail,
            "screenshot": shot,
        }

    def _closed(self, page) -> bool:
        try:
            return page.is_closed()
        except Exception:  # noqa: BLE001
            return True

    def _interpret(self, info: dict) -> tuple[str, str] | None:
        kakao = info.get("kakao")
        if isinstance(kakao, dict):
            status = str(kakao.get("status") or "success").lower()
            message = str(kakao.get("message") or "").strip()
            mapping = {"success": "success", "warning": "warning", "error": "error", "stopped": "stopped"}
            if status in mapping:
                if not message:
                    message = {
                        "success": "작업이 정상적으로 끝났습니다.",
                        "warning": "일부 항목 확인이 필요합니다.",
                        "error": "실행 중 오류가 발생했습니다.",
                        "stopped": "중지되었습니다.",
                    }[status]
                return mapping[status], message
        done = info.get("autoDone")
        if done not in (None, False, 0, "", "false"):
            if isinstance(done, dict):
                message = str(done.get("message") or "완료 신호를 받았습니다.")
                status = str(done.get("status") or "success").lower()
                if status not in ("success", "warning", "error", "stopped"):
                    status = "success"
            elif isinstance(done, str):
                message, status = done or "완료 신호를 받았습니다.", "success"
            else:
                message, status = "완료 신호를 받았습니다.", "success"
            return status, message
        wony = info.get("wony")
        if isinstance(wony, dict) and wony.get("status"):
            status = str(wony.get("status")).lower()
            if status in ("success", "warning", "error", "stopped"):
                return status, str(wony.get("message") or "완료")
        ui_state = info.get("uiState")
        if ui_state in UI_STATE_MAP:
            status = UI_STATE_MAP[ui_state]
            message = info.get("uiLatest") or {
                "success": "작업이 정상적으로 끝났습니다.",
                "warning": "일부 항목 확인이 필요합니다.",
                "error": "실행 중 오류가 발생했습니다.",
                "stopped": "중지되었습니다.",
            }[status]
            return status, str(message)
        return None

    def _detail_from_probe(self, info: dict) -> str:
        lines: list[str] = []
        if info.get("url"):
            lines.append(f"현재 주소: {info['url']}")
        if info.get("title"):
            lines.append(f"페이지 제목: {info['title']}")
        if info.get("uiState"):
            lines.append(f"진행 상태: {info['uiState']}")
        if info.get("uiLatest"):
            lines.append(f"마지막 메시지: {info['uiLatest']}")
        if info.get("kakao"):
            try:
                lines.append("결과: " + json.dumps(info["kakao"], ensure_ascii=False)[:800])
            except Exception:  # noqa: BLE001
                lines.append(f"결과: {info['kakao']}")
        for row in info.get("uiLogs") or []:
            lines.append(f"· {row}")
        return "\n".join(lines)[:3000]

    def _wait_custom(self, context, pages: list, expression: str, deadline: float) -> bool:
        while time.time() < deadline:
            if self.stop_run.is_set():
                return False
            self._sync_pages(pages)
            alive = [p for p in pages if not self._closed(p)]
            if not alive:
                return False
            for candidate in alive:
                try:
                    if expression.startswith("css="):
                        if candidate.query_selector(expression[4:]):
                            return True
                    elif expression.startswith("text="):
                        body = candidate.inner_text("body", timeout=3000) or ""
                        if expression[5:] in body:
                            return True
                    elif expression.startswith("url="):
                        if expression[4:] in candidate.url:
                            return True
                    else:
                        js = "() => { try { return Boolean(" + expression + "); } catch (e) { return false; } }"
                        if candidate.evaluate(js):
                            return True
                except Exception:  # noqa: BLE001
                    continue
            self._pump(alive[0], 1.5)
        return False

    # ------------------------------------------------------------- login wait
    def _show_login_banner(self, page, message: str) -> None:
        try:
            page.evaluate(LOGIN_BANNER_JS, message)
        except Exception:  # noqa: BLE001
            pass

    def _hide_login_banner(self, page) -> None:
        try:
            page.evaluate(LOGIN_BANNER_REMOVE_JS)
        except Exception:  # noqa: BLE001
            pass

    def _login_ready(self, context, step: dict) -> bool:
        url_cond = (step.get("url") or "").strip()
        selector = (step.get("selector") or "").strip()
        for candidate in context.pages:
            if self._closed(candidate):
                continue
            try:
                if selector:
                    frame = self._step_frame(candidate, step, 3000)
                    if frame is not None and frame.query_selector(selector):
                        return True
                    continue
                if url_cond:
                    if url_cond in (candidate.url or ""):
                        return True
                    continue
                current = (candidate.url or "").lower()
                looks_login = any(token in current for token in LOGIN_URL_HINTS)
                has_password = False
                try:
                    has_password = bool(candidate.query_selector("input[type=password]"))
                except Exception:  # noqa: BLE001
                    has_password = False
                if looks_login or has_password:
                    continue
                try:
                    body = (candidate.inner_text("body", timeout=2500) or "").strip()
                except Exception:  # noqa: BLE001
                    body = ""
                if body:
                    try:
                        frame = candidate.main_frame
                        if frame.query_selector("form input[type=password]"):
                            continue
                    except Exception:  # noqa: BLE001
                        pass
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False

    def _wait_for_login(self, context, page, task: dict, step: dict) -> dict | None:
        """사람이 직접 인증할 때까지 기다린다. 완료되면 None, 실패면 결과 dict."""
        timeout_ms = int(step.get("timeoutMs") or 600_000)
        limit = min(timeout_ms, 3_600_000) / 1000.0
        banner = step.get("message") or "🔐 은행 로그인을 완료하면 자동으로 이어집니다. (인증서·간편인증 선택 후 진행)"
        try:
            page.bring_to_front()
        except Exception:  # noqa: BLE001
            pass
        self._show_login_banner(page, banner)
        self.login_wait_skip.clear()
        self._progress("🔐 로그인 대기 — 브라우저에서 인증을 완료해 주세요.")
        started = time.time()
        last_note = 0.0
        try:
            while True:
                if self.stop_run.is_set():
                    return {"status": "stopped", "message": "사용자가 실행을 중지했습니다."}
                if self.login_wait_skip.is_set():
                    self._progress("로그인 대기를 건너뛰고 다음 단계로 진행합니다.")
                    return None
                if self._login_ready(context, step):
                    waited = time.time() - started
                    self._progress(f"✅ 로그인 확인됨 ({waited:.0f}초 대기) · 다음 단계로 진행합니다.")
                    return None
                alive = [p for p in context.pages if not self._closed(p)]
                if not alive:
                    return {"status": "error", "message": "로그인 대기 중 브라우저 창이 닫혔습니다."}
                self._sync_pages(context.pages)
                if time.time() - started >= limit:
                    shot = self._screenshot(page, task, "login-timeout")
                    return {
                        "status": "login_required",
                        "message": "로그인 대기 시간이 초과되었습니다. 브라우저에서 로그인한 뒤 다시 실행해 주세요.",
                        "detail": f"대기 제한: {int(limit)}초\n현재 주소: {self._safe_url(page)}",
                        "screenshot": shot,
                    }
                if time.time() - last_note >= 15:
                    last_note = time.time()
                    self._progress(f"🔐 로그인 대기 중… ({int(time.time() - started)}초 경과)")
                self._drain_downloads()
                self._pump(alive[0], 2.0)
        finally:
            self._hide_login_banner(page)

    # ------------------------------------------------------------- steps mode
    def _run_steps(self, context, page, task: dict, deadline: float) -> dict:
        steps = task.get("steps") or []
        if not steps:
            return {"status": "error", "message": "실행할 단계가 없습니다. 🎬 녹화하기로 동작을 기록해 주세요."}
        if task.get("waitForLogin"):
            waited_from = time.time()
            login_step = {
                "type": "wait_for_login",
                "url": task.get("loginUrl") or "",
                "selector": task.get("loginSelector") or "",
                "timeoutMs": int(task.get("loginTimeoutMin") or 10) * 60_000,
            }
            outcome = self._wait_for_login(context, page, task, login_step)
            deadline += time.time() - waited_from
            if outcome:
                return outcome

        if task.get("startUrl") and not (steps and steps[0].get("type") == "goto"):
            self._goto(page, task["startUrl"])

        for index, step in enumerate(steps, 1):
            if time.time() > deadline:
                return {"status": "error", "message": f"제한 시간 초과 (단계 {index}/{len(steps)})"}
            if self.stop_run.is_set():
                return {"status": "stopped", "message": "사용자가 실행을 중지했습니다."}

            if step.get("type") == "wait_for_login":
                waited_from = time.time()
                outcome = self._wait_for_login(context, page, task, step)
                deadline += time.time() - waited_from
                if outcome:
                    return outcome
                self._drain_downloads()
                continue

            self._sync_pages(context.pages)

            label = step.get("description") or step.get("selector") or step.get("url") or step.get("type")
            self._progress(f"[{index}/{len(steps)}] {step.get('type')} · {mask_text(str(label), 120)}")
            try:
                self._apply_step(context, page, step)
            except Exception as exc:  # noqa: BLE001
                shot = self._screenshot(page, task, f"step{index}")
                first = str(exc).splitlines()[0] if str(exc) else "단계 실행 오류"
                return {
                    "status": "error",
                    "message": f"{index}번째 단계 실패: {mask_text(first, 300)}",
                    "detail": f"단계: {step}\n\n{traceback.format_exc()[-2500:]}",
                    "screenshot": shot,
                }
            self._drain_downloads()
            pause = int(step.get("pauseAfterMs") or 0)
            if pause:
                self._pump(page, pause / 1000.0)
        self._pump(page, 1.0)
        self._drain_downloads()
        self._progress("모든 단계를 실행했습니다.")
        return {
            "status": "success",
            "message": f"{len(steps)}개 단계를 실행했습니다.",
            "detail": f"최종 주소: {self._safe_url(page)}",
        }

    def _apply_step(self, context, page, step: dict) -> None:
        stype = step.get("type")
        timeout = int(step.get("timeoutMs") or 30_000)
        if stype == "goto":
            self._goto(page, step.get("url") or "")
            return
        if stype == "screenshot":
            page.screenshot(full_page=False)
            return
        if stype == "wait":
            self._pump(page, max(0, int(step.get("ms") or 1000)) / 1000.0)
            return

        frame = self._frame_or_fail(page, step, timeout)

        if stype == "click":
            try:
                frame.click(step.get("selector"), timeout=timeout)
            except Exception as exc:  # noqa: BLE001
                if "download is starting" in str(exc).lower():
                    return
                raise
        elif stype == "fill":
            frame.fill(step.get("selector"), step.get("value") or "", timeout=timeout)
        elif stype == "select":
            frame.select_option(step.get("selector"), value=step.get("value") or "", timeout=timeout)
        elif stype == "press":
            target = step.get("selector") or "body"
            frame.press(target, step.get("key") or "Enter", timeout=timeout)
        elif stype == "waitFor":
            frame.wait_for_selector(step.get("selector"), timeout=timeout)
        elif stype == "scroll":
            amount = int(step.get("amount") or 600)
            if step.get("selector"):
                frame.locator(step.get("selector")).first.scroll_into_view_if_needed(timeout=timeout)
            else:
                page.mouse.wheel(0, amount)
            self._pump(page, 0.4)
        else:
            raise ValueError(f"알 수 없는 단계: {stype}")

    # ------------------------------------------------------------- misc
    def _looks_like_login(self, page) -> bool:
        try:
            url = (page.url or "").lower()
        except Exception:  # noqa: BLE001
            return False
        if any(token in url for token in LOGIN_URL_HINTS):
            return True
        try:
            body = page.inner_text("body", timeout=3000)[:3000]
        except Exception:  # noqa: BLE001
            return False
        return any(hint in body for hint in LOGIN_HINTS)

    def _screenshot(self, page, task: dict, tag: str) -> str | None:
        try:
            folder = runs_dir() / (task.get("id") or "task")
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{tag}.png"
            page.screenshot(path=str(path), full_page=False, timeout=15_000)
            return str(path)
        except Exception:  # noqa: BLE001
            return None

    # ------------------------------------------------------------------ login window
    def _do_login(self, payload: dict) -> None:
        from playwright.sync_api import sync_playwright

        url = payload.get("url") or ""
        self.login_state.update({"active": True, "message": "브라우저를 여는 중입니다…"})
        try:
            with sync_playwright() as pw:
                context = self._launch(pw, {"name": "_login"}, headless=False)
                try:
                    page = self._active_page(context)
                    self._attach_page(page)
                    if url:
                        try:
                            page.goto(url, wait_until="domcontentloaded", timeout=60_000)
                        except Exception as exc:  # noqa: BLE001
                            LOG.warning("login goto failed: %s", exc)
                    self.login_state.update({"active": True, "message": "로그인 후 창을 닫아 주세요."})
                    while not self.login_stop.is_set() and not self.stopping.is_set():
                        try:
                            if not context.pages:
                                break
                            page.wait_for_timeout(500)
                        except Exception:  # noqa: BLE001
                            break
                finally:
                    try:
                        context.close()
                    except Exception:  # noqa: BLE001
                        pass
            self.login_state.update(
                {"active": False, "closedAt": iso(), "message": "로그인 창이 닫혔습니다. 세션이 저장되었습니다."}
            )
        except Exception as exc:  # noqa: BLE001
            LOG.exception("login window failed")
            self.login_state.update({"active": False, "closedAt": iso(), "message": f"로그인 창 오류: {exc}"})

    # ------------------------------------------------------------------ recorder
    def _do_record(self, payload: dict) -> None:
        from playwright.sync_api import sync_playwright

        url = payload.get("url") or ""
        steps: list[dict] = []
        state = {"action": None}
        started_at = iso()
        self.record_state.update({"status": "recording", "message": "브라우저에서 동작을 기록하세요."})

        def on_bridge(source, payload_text=None, *_):
            if not payload_text:
                return
            try:
                data = json.loads(payload_text)
            except (TypeError, ValueError):
                return
            if data.get("kind") == "step" and isinstance(data.get("step"), dict):
                item = dict(data["step"])
                item.setdefault("ts", int(time.time() * 1000))
                steps.append(item)
                self.record_state["count"] = len(steps)
            elif data.get("kind") == "action":
                state["action"] = data.get("action")

        recorder_js = (resource("app", "web", "recorder.js")).read_text(encoding="utf-8")

        try:
            with sync_playwright() as pw:
                context = self._launch(pw, {"name": "_record"}, headless=False)
                try:
                    context.expose_binding("__wonyBridge", on_bridge)
                    context.add_init_script(script=recorder_js)
                    page = self._active_page(context)
                    self._attach_page(page)

                    last_url = {"v": ""}

                    def attach_nav(p):
                        def on_nav(frame):
                            try:
                                if frame.parent_frame is not None:
                                    return
                                current = frame.url
                            except Exception:  # noqa: BLE001
                                return
                            if not current or current.startswith("about:"):
                                return
                            if current == last_url["v"]:
                                return
                            last_url["v"] = current
                            steps.append(
                                {
                                    "type": "goto",
                                    "url": current,
                                    "description": "페이지 이동",
                                    "ts": int(time.time() * 1000),
                                }
                            )
                            self.record_state["count"] = len(steps)

                        p.on("framenavigated", on_nav)

                    attach_nav(page)
                    self._attached_pages = {id(page)}

                    def on_new_page(new_page):
                        self._progress(f"새 창/탭 열림: {mask_text(new_page.url, 120)}")

                    context.on("page", on_new_page)

                    if url:
                        try:
                            page.goto(url, wait_until="domcontentloaded", timeout=60_000)
                        except Exception as exc:  # noqa: BLE001
                            LOG.warning("record goto failed: %s", exc)
                        last_url["v"] = self._safe_url(page)
                    self.record_state.update({"status": "recording", "message": "브라우저에서 동작을 기록하세요."})

                    deadline = time.time() + 1800
                    while time.time() < deadline:
                        if state["action"] or self.record_stop.is_set():
                            break
                        try:
                            if not context.pages:
                                break
                            for extra_page in list(context.pages):
                                if id(extra_page) in self._attached_pages:
                                    continue
                                self._attached_pages.add(id(extra_page))
                                self._attach_page(extra_page)
                                attach_nav(extra_page)
                            page.wait_for_timeout(400)
                        except Exception:  # noqa: BLE001
                            break
                finally:
                    try:
                        context.close()
                    except Exception:  # noqa: BLE001
                        pass

            if state["action"] == "cancel":
                self.record_state.update(
                    {"status": "cancelled", "endedAt": iso(), "message": "녹화를 취소했습니다."}
                )
                return

            steps.sort(key=lambda s: s.get("ts") or 0)
            cleaned: list[dict] = []
            for item in steps:
                item = {k: v for k, v in item.items() if k != "ts"}
                if cleaned:
                    prev = cleaned[-1]
                    if (
                        item.get("type") == "fill"
                        and prev.get("type") == "fill"
                        and item.get("selector") == prev.get("selector")
                        and item.get("value") == prev.get("value")
                        and item.get("frameUrl") == prev.get("frameUrl")
                    ):
                        continue
                    if item.get("type") == "goto" and prev.get("type") == "goto" and item.get("url") == prev.get("url"):
                        continue
                cleaned.append(item)
            normalized = normalize_steps(cleaned)
            self.record_state = {
                "status": "done" if normalized else "empty",
                "steps": normalized,
                "count": len(normalized),
                "startedAt": started_at,
                "endedAt": iso(),
                "message": f"{len(normalized)}개 단계를 기록했습니다." if normalized else "기록된 동작이 없습니다.",
            }
        except Exception as exc:  # noqa: BLE001
            LOG.exception("recorder failed")
            self.record_state = {
                "status": "error",
                "steps": [],
                "count": 0,
                "startedAt": started_at,
                "endedAt": iso(),
                "message": f"녹화 실패: {exc}",
            }
