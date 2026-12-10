/* WonyAutoRunner 대시보드 */
(function () {
  "use strict";

  const CFG = window.__WONY__ || { token: "", version: "?", port: 0 };
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

  const STATUS = {
    success: { label: "성공", cls: "green" },
    warning: { label: "확인 필요", cls: "amber" },
    error: { label: "오류", cls: "red" },
    login_required: { label: "로그인 필요", cls: "violet" },
    stopped: { label: "중지", cls: "gray" }
  };
  const MODE_LABEL = { steps: "단계 재생", script: "JS/북마클릿" };
  const STEP_LABEL = {
    goto: "페이지 이동", click: "클릭", fill: "입력", press: "키 누르기", select: "드롭다운",
    wait: "대기", waitFor: "요소 기다리기", scroll: "스크롤", wait_for_login: "로그인 대기", screenshot: "화면 캡처"
  };

  let STATE = null;
  let editing = null;
  let steps = [];
  let mode = "steps";
  let recordPoll = null;
  let loginPoll = null;

  /* ------------------------------------------------------------------ utils */
  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[ch]));
  }

  function toast(message, isError) {
    const el = $("#toast");
    el.textContent = message;
    el.classList.remove("hidden");
    el.classList.toggle("error", !!isError);
    clearTimeout(toast._t);
    toast._t = setTimeout(() => el.classList.add("hidden"), 4200);
  }

  async function api(path, opts) {
    opts = opts || {};
    const headers = { "X-Wony-Token": CFG.token };
    let body;
    if (opts.raw != null) {
      headers["Content-Type"] = "application/json";
      body = opts.raw;
    } else if (opts.body) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(opts.body);
    }
    const res = await fetch(path, { method: opts.method || "GET", headers, body, cache: "no-store" });
    let data = null;
    try { data = await res.json(); } catch (e) { data = { ok: false, message: "서버 응답을 읽지 못했습니다." }; }
    if (!res.ok) {
      const err = new Error((data && data.message) || ("HTTP " + res.status));
      err.data = data;
      throw err;
    }
    return data;
  }

  function fmtTime(isoText) {
    if (!isoText) return "-";
    const d = new Date(isoText);
    if (isNaN(d)) return isoText;
    const p = (n) => String(n).padStart(2, "0");
    return `${d.getMonth() + 1}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  function statusBadge(status) {
    const meta = STATUS[status] || { label: status || "-", cls: "gray" };
    return `<span class="badge ${meta.cls}">${esc(meta.label)}</span>`;
  }

  function openModal(id) { $("#" + id).classList.remove("hidden"); }
  function closeModal(id) { $("#" + id).classList.add("hidden"); }

  /* ------------------------------------------------------------------ state poll */
  async function refresh() {
    try {
      STATE = await api("/api/state");
      render();
    } catch (err) {
      const chip = $("#statusChip");
      chip.textContent = "연결 끊김";
      chip.className = "chip off";
      console.error(err);
    }
  }

  function render() {
    if (!STATE) return;
    const st = STATE;
    $("#version").textContent = st.version;

    const chip = $("#statusChip");
    if (st.engine.busy) {
      chip.textContent = "실행 중";
      chip.className = "chip busy";
    } else {
      chip.textContent = "대기 중";
      chip.className = "chip";
    }

    renderBanner(st);
    renderNow(st);
    renderTasks(st);
    renderRuns(st);
    $("#dataDir").textContent = st.dataDir;
    $("#taskSummary").textContent = `${st.tasks.length}개 작업 · 사용 중 ${st.tasks.filter((t) => t.enabled).length}개`;
  }

  function renderBanner(st) {
    const el = $("#banner");
    const browser = st.browser || {};
    if (browser.available === false) {
      el.className = "banner error";
      el.innerHTML = "⚠️ 브라우저를 실행하지 못했습니다. Microsoft Edge 또는 Google Chrome 설치를 확인해 주세요.<br><span class='hint'>" +
        esc(browser.error || "") + "</span>";
      return;
    }
    if (!st.tasks.length) {
      el.className = "banner hidden";
      return;
    }
    el.className = "banner hidden";
  }

  function renderNow(st) {
    const title = $("#nowTitle");
    const sub = $("#nowSub");
    const actions = $("#nowActions");
    const logBox = $("#runLogBox");
    const current = st.engine.current;

    if (current) {
      title.textContent = `▶ ${current.name} 실행 중`;
      const waitMatch = (current.progress || "").indexOf("로그인 대기") >= 0;
      sub.textContent = current.progress || "진행 중…";
      actions.innerHTML =
        (waitMatch ? '<button class="btn tiny accent" id="btnLoginContinue">로그인 완료 · 계속</button>' : "") +
        '<button class="btn tiny danger" id="btnStop">중지</button>';
      const btnStop = $("#btnStop");
      if (btnStop) btnStop.onclick = () => api("/api/stop", { method: "POST" }).then((r) => toast(r.message));
      const btnLogin = $("#btnLoginContinue");
      if (btnLogin) btnLogin.onclick = () => api("/api/login/continue", { method: "POST" }).then((r) => toast(r.message));
      logBox.classList.remove("hidden");
      const rows = (current && st.engine.currentLogs) || [];
      $("#runLog").innerHTML = rows.map((r) => `[${esc(r.t)}] ${esc(r.m)}`).join("\n");
      logBox.scrollTop = logBox.scrollHeight;
    } else {
      logBox.classList.add("hidden");
      const upcoming = st.tasks
        .filter((t) => t.enabled && t.nextRun)
        .sort((a, b) => (a.nextRun < b.nextRun ? -1 : 1))[0];
      if (upcoming) {
        title.textContent = "대기 중";
        sub.textContent = `다음 예약: ${upcoming.name} · ${upcoming.nextRunText}`;
      } else if (!st.tasks.length) {
        title.textContent = "아직 작업이 없습니다";
        sub.textContent = "오른쪽 [+ 새 작업] 으로 첫 작업을 만들어 보세요.";
      } else {
        title.textContent = "대기 중";
        sub.textContent = "예약이 꺼져 있거나 수동 실행만 하는 작업입니다.";
      }
      actions.innerHTML = '<button class="btn tiny ghost" id="btnNowNew">+ 새 작업</button>';
      const b = $("#btnNowNew");
      if (b) b.onclick = () => openTask(null);
    }
  }

  function renderTasks(st) {
    const list = $("#taskList");
    if (!st.tasks.length) {
      list.innerHTML = '<div class="empty">아직 작업이 없습니다.<br>은행 계좌조회·엑셀저장, 카카오 상담 백업처럼 반복하는 일을 등록해 두세요.</div>';
      return;
    }
    list.innerHTML = st.tasks.map((task) => {
      const last = task.lastRun;
      const frameCount = (task.steps || []).filter((s) => s.frameUrl || s.frameSelector).length;
      const loginFlag = task.waitForLogin || (task.steps || []).some((s) => s.type === "wait_for_login");
      const badges = [
        `<span class="badge blue">${esc(task.scheduleText)}</span>`,
        `<span class="badge gray">${esc(MODE_LABEL[task.mode] || task.mode)}</span>`,
        `<span class="badge ${task.windowMode === "background" ? "gray" : "green"}">${task.windowMode === "background" ? "백그라운드" : "화면 표시"}</span>`
      ];
      if (loginFlag) badges.push('<span class="badge violet">로그인 대기</span>');
      if (frameCount) badges.push(`<span class="badge violet">iframe ${frameCount}단계</span>`);
      const dlCount = ((last && last.downloads) || []).length;
      if (dlCount) badges.push(`<span class="badge amber">저장 파일 ${dlCount}</span>`);

      const lastLine = last
        ? `${fmtTime(last.at)} ${statusBadge(last.status)} <b>${esc(last.durationText || "")}</b> · ${esc(last.message || "")}`
        : "아직 실행 기록이 없습니다.";

      return `
      <article class="task ${task.enabled ? "" : "disabled"} ${task.running ? "running" : ""}" data-id="${esc(task.id)}">
        <div class="task-head">
          <div>
            <div class="task-title">${esc(task.name)}</div>
            ${task.note ? `<div class="task-note">${esc(task.note)}</div>` : ""}
          </div>
          <label class="switch" title="사용/중지">
            <input type="checkbox" data-act="toggle" ${task.enabled ? "checked" : ""}>
            <span></span>
          </label>
        </div>
        <div class="task-meta">${badges.join("")}</div>
        <div class="task-last">${lastLine}</div>
        <div class="task-last">다음 예약: <b>${esc(task.nextRunText || "수동만")}</b></div>
        <div class="task-actions">
          <button class="btn tiny primary" data-act="run">▶ 지금 실행</button>
          <button class="btn tiny" data-act="edit">수정</button>
          <button class="btn tiny" data-act="folder">📂 저장 폴더</button>
          <button class="btn tiny" data-act="dup">복제</button>
          <button class="btn tiny danger" data-act="del">삭제</button>
        </div>
      </article>`;
    }).join("");
  }

  function renderRuns(st) {
    const rows = st.runs || [];
    if (!rows.length) {
      $("#runs").innerHTML = '<p class="muted">실행 기록이 아직 없습니다.</p>';
      return;
    }
    $("#runs").innerHTML = rows.map((run, i) => `
      <div class="run-row" data-run="${i}">
        <span class="muted">${fmtTime(run.ts)}</span>
        <span class="run-name">${esc(run.name || "-")}<span class="run-msg"> · ${esc(run.message || "")}</span></span>
        ${statusBadge(run.status)}
        <span class="muted run-dur">${esc(run.durationSec != null ? run.durationSec + "초" : "")}</span>
      </div>`).join("");
  }

  /* ------------------------------------------------------------------ task list actions */
  $("#taskList").addEventListener("click", async (ev) => {
    const card = ev.target.closest(".task");
    if (!card) return;
    const id = card.dataset.id;
    const act = ev.target.dataset.act;
    if (!act) return;
    try {
      if (act === "run") {
        const r = await api(`/api/tasks/${id}/run`, { method: "POST" });
        toast(r.message || "실행을 시작했습니다.");
        refresh();
      } else if (act === "edit") {
        const task = STATE.tasks.find((t) => t.id === id);
        if (task) openTask(task);
      } else if (act === "toggle") {
        await api(`/api/tasks/${id}/toggle`, { method: "POST" });
        refresh();
      } else if (act === "dup") {
        await api(`/api/tasks/${id}/duplicate`, { method: "POST" });
        toast("작업을 복제했습니다. (사용 안 함 상태)");
        refresh();
      } else if (act === "del") {
        if (!confirm("이 작업을 삭제할까요? 되돌릴 수 없습니다.")) return;
        await api(`/api/tasks/${id}`, { method: "DELETE" });
        toast("삭제했습니다.");
        refresh();
      } else if (act === "folder") {
        const r = await api("/api/open-folder", { method: "POST", body: { taskId: id } });
        if (!r.ok) toast(r.message || "폴더를 열지 못했습니다.", true);
      }
    } catch (err) {
      toast(err.message, true);
    }
  });

  $("#runs").addEventListener("click", (ev) => {
    const row = ev.target.closest(".run-row");
    if (!row) return;
    const run = STATE.runs[Number(row.dataset.run)];
    if (run) showRunDetail(run);
  });

  function showRunDetail(run) {
    $("#runModalTitle").textContent = `${run.name || "실행"} · ${fmtTime(run.ts)}`;
    const task = STATE.tasks.find((t) => t.id === run.taskId);
    const downloads = (run.downloads || (task && task.lastRun && task.lastRun.downloads) || []);
    const logs = (task && task.lastRun && task.lastRun.logs) || [];
    const html = [];
    html.push(`<div class="detail-block"><h3>상태</h3><div>${statusBadge(run.status)} <b>${esc(run.message || "")}</b></div>` +
      `<div class="muted">${fmtTime(run.ts)} · ${esc(run.trigger === "schedule" ? "예약 실행" : "수동 실행")} · ${esc(String(run.durationSec || 0))}초</div></div>`);
    if (run.detail) html.push(`<div class="detail-block"><h3>상세</h3><pre class="detail-pre">${esc(run.detail)}</pre></div>`);
    if (downloads.length) {
      html.push('<div class="detail-block"><h3>저장된 파일</h3><div class="file-list">' +
        downloads.map((p) => `<span>${esc(p)}</span>`).join("") + "</div>" +
        (task ? `<button class="btn tiny" id="btnOpenDl">📂 저장 폴더 열기</button>` : "") + "</div>");
    }
    if (logs.length) {
      html.push(`<div class="detail-block"><h3>진행 로그</h3><pre class="detail-pre">${esc(logs.map((l) => `[${l.t}] ${l.m}`).join("\n"))}</pre></div>`);
    }
    if (run.screenshot) html.push(`<div class="detail-block"><h3>화면 캡처</h3><div class="muted">${esc(run.screenshot)}</div></div>`);
    $("#runModalBody").innerHTML = html.join("");
    const openBtn = $("#btnOpenDl");
    if (openBtn && task) {
      openBtn.onclick = () => api("/api/open-folder", { method: "POST", body: { taskId: task.id } });
    }
    openModal("runModal");
  }

  /* ------------------------------------------------------------------ task editor */
  function openTask(task) {
    editing = task ? JSON.parse(JSON.stringify(task)) : null;
    steps = task ? JSON.parse(JSON.stringify(task.steps || [])) : [];
    $("#taskModalTitle").textContent = task ? "작업 수정" : "새 작업";
    $("#fName").value = task ? task.name : "";
    $("#fUrl").value = task ? task.startUrl : "";
    $("#fNote").value = task ? task.note || "" : "";
    $("#fScript").value = task ? task.script || "" : "";
    $("#fWaitFor").value = task ? task.waitFor || "" : "";
    $("#fSettle").value = task ? task.settleSeconds : 20;
    $("#fWindow").value = task ? task.windowMode : "visible";
    $("#fTimeout").value = task ? task.timeoutSeconds : 600;
    $("#fDownloadDir").value = task ? task.downloadDir || "" : "";
    $("#fEnabled").checked = task ? !!task.enabled : true;
    $("#fWaitLogin").checked = task ? !!task.waitForLogin : false;
    $("#fLoginSelector").value = task ? task.loginSelector || "" : "";
    $("#fLoginUrl").value = task ? task.loginUrl || "" : "";
    $("#fLoginTimeout").value = task ? task.loginTimeoutMin || 10 : 10;
    const sc = (task && task.schedule) || { type: "manual", time: "09:00" };
    $("#fScheduleType").value = sc.type || "manual";
    $("#fScheduleTime").value = sc.time || "09:00";
    $("#fScheduleDay").value = sc.day || 1;
    $$("#fDays input").forEach((box) => {
      box.checked = (sc.days || [0, 1, 2, 3, 4]).map(Number).indexOf(Number(box.value)) >= 0;
    });
    $("#btnDeleteTask").classList.toggle("hidden", !task);
    setMode((task && task.mode) || "steps");
    toggleScheduleFields();
    toggleLoginFields();
    renderSteps();
    openModal("taskModal");
  }

  function setMode(next) {
    mode = next;
    $$(".seg-btn").forEach((btn) => btn.classList.toggle("active", btn.dataset.mode === next));
    $("#stepsPane").classList.toggle("hidden", next !== "steps");
    $("#scriptPane").classList.toggle("hidden", next !== "script");
    $("#modeHint").textContent = next === "steps"
      ? "녹화하기로 클릭·입력을 기록하면 그대로 재생합니다. 은행 계좌조회·엑셀저장처럼 순서가 있는 일에 좋습니다."
      : "북마클릿 코드나 자바스크립트를 페이지에서 실행합니다. 카카오 상담 백업처럼 완료 결과를 남기는 코드에 좋습니다.";
  }

  $$(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => setMode(btn.dataset.mode));
  });

  function toggleScheduleFields() {
    const type = $("#fScheduleType").value;
    $("#scheduleTimeField").classList.toggle("hidden", type === "manual");
    $("#scheduleDaysField").classList.toggle("hidden", type !== "weekly");
    $("#scheduleDayField").classList.toggle("hidden", type !== "monthly");
  }
  $("#fScheduleType").addEventListener("change", toggleScheduleFields);

  function toggleLoginFields() {
    $("#loginFields").classList.toggle("hidden", !$("#fWaitLogin").checked);
  }
  $("#fWaitLogin").addEventListener("change", toggleLoginFields);

  /* ------------------------------------------------------------------ steps editor */
  function renderSteps() {
    const box = $("#stepsList");
    if (!steps.length) {
      box.innerHTML = '<p class="muted" style="padding:8px 2px">단계가 없습니다. [🎬 녹화하기] 로 기록하거나 [단계 추가] 로 직접 넣으세요.</p>';
      return;
    }
    box.innerHTML = steps.map((step, i) => {
      const type = step.type;
      const primary = type === "goto" ? (step.url || "") : (step.selector || "");
      let value = "";
      if (type === "fill" || type === "select") value = step.value || "";
      else if (type === "press") value = step.key || "Enter";
      else if (type === "wait") value = step.ms != null ? step.ms : 2000;
      else if (type === "scroll") value = step.amount != null ? step.amount : 600;
      else if (type === "wait_for_login") value = step.url || "";
      const extra = type === "wait_for_login" ? Math.round((step.timeoutMs || 600000) / 60000) : "";
      const options = Object.keys(STEP_LABEL).map((key) =>
        `<option value="${key}" ${key === type ? "selected" : ""}>${esc(STEP_LABEL[key])}</option>`).join("");
      const ph = {
        goto: "https://…", click: "CSS 선택자 (예: #btnSave)", waitFor: "CSS 선택자",
        fill: "CSS 선택자", select: "CSS 선택자", press: "CSS 선택자(선택)",
        wait_for_login: "로그인 완료 요소 선택자(선택)", scroll: "CSS 선택자(선택)"
      }[type] || "";
      const vph = {
        fill: "입력할 값", select: "선택할 값(value)", press: "Enter",
        wait: "밀리초 (예: 2000)", scroll: "픽셀 (예: 600)", wait_for_login: "완료 URL 포함 문자열(선택)"
      }[type] || "";
      const frameTag = (step.frameUrl || step.frameSelector)
        ? `<span class="frame-tag" title="${esc(step.frameUrl || step.frameSelector)}">iframe</span>` : "";
      return `
      <div class="step" data-index="${i}" data-type="${esc(type)}">
        <span class="step-num">${i + 1}</span>
        <select class="s-type">${options}</select>
        <input class="s-sel" type="text" placeholder="${esc(ph)}" value="${esc(primary)}">
        <input class="s-val" type="text" placeholder="${esc(vph)}" value="${esc(value)}">
        <span class="extras">${type === "wait_for_login" ? `<input class="s-extra" type="number" min="1" max="60" value="${esc(extra)}" title="최대 대기(분)">` : ""}</span>
        <span class="frames">${frameTag}</span>
        <span class="moves">
          <button class="icon" data-move="up" title="위로">↑</button>
          <button class="icon" data-move="down" title="아래로">↓</button>
          <button class="icon" data-move="del" title="삭제">✕</button>
        </span>
      </div>`;
    }).join("");
  }

  $("#stepsList").addEventListener("change", (ev) => {
    const row = ev.target.closest(".step");
    if (!row) return;
    if (ev.target.classList.contains("s-type")) {
      const idx = Number(row.dataset.index);
      const nextType = ev.target.value;
      const all = collectSteps();
      const prev = all[idx] || {};
      const rebuilt = { type: nextType };
      if (prev.frameUrl) rebuilt.frameUrl = prev.frameUrl;
      if (prev.frameSelector) rebuilt.frameSelector = prev.frameSelector;
      if (nextType === "wait") rebuilt.ms = 2000;
      if (nextType === "scroll") rebuilt.amount = 600;
      if (nextType === "press") rebuilt.key = "Enter";
      if (nextType === "wait_for_login") rebuilt.timeoutMs = 600000;
      if (nextType === "goto") rebuilt.url = $(".s-sel", row).value.trim();
      all[idx] = rebuilt;
      steps = all;
      renderSteps();
    }
  });

  $("#stepsList").addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-move]");
    if (!btn) return;
    const row = btn.closest(".step");
    const idx = Number(row.dataset.index);
    const action = btn.dataset.move;
    steps = collectSteps();
    if (action === "del") steps.splice(idx, 1);
    else if (action === "up" && idx > 0) [steps[idx - 1], steps[idx]] = [steps[idx], steps[idx - 1]];
    else if (action === "down" && idx < steps.length - 1) [steps[idx + 1], steps[idx]] = [steps[idx], steps[idx + 1]];
    else return;
    renderSteps();
  });

  function collectStepAt(row, idx, forcedType) {
    const prev = steps[idx] || {};
    const type = forcedType || $(".s-type", row).value;
    const sel = ($(".s-sel", row) && $(".s-sel", row).value.trim()) || "";
    const val = ($(".s-val", row) && $(".s-val", row).value) || "";
    const extra = $(".s-extra", row) ? Number($(".s-extra", row).value) || 10 : 10;
    const out = { type, description: prev.description || "" };
    if (prev.frameUrl) out.frameUrl = prev.frameUrl;
    if (prev.frameSelector) out.frameSelector = prev.frameSelector;
    if (prev.secret) out.secret = true;
    if (type === "goto") out.url = sel;
    else if (type === "wait_for_login") { out.selector = sel; out.url = val; out.timeoutMs = extra * 60000; }
    else if (type === "wait") out.ms = Number(val) || 2000;
    else if (type === "scroll") { out.selector = sel; out.amount = Number(val) || 600; }
    else if (type === "press") { out.selector = sel; out.key = val || "Enter"; }
    else if (type === "fill" || type === "select") { out.selector = sel; out.value = val; }
    else out.selector = sel;
    return out;
  }

  function collectSteps() {
    return $$("#stepsList .step").map((row) => collectStepAt(row, Number(row.dataset.index)));
  }

  $("#btnAddStep").addEventListener("click", () => {
    const type = $("#addStepType").value;
    steps = collectSteps();
    const blank = { type };
    if (type === "wait") blank.ms = 2000;
    if (type === "scroll") blank.amount = 600;
    if (type === "press") blank.key = "Enter";
    if (type === "wait_for_login") blank.timeoutMs = 600000;
    if (type === "goto") blank.url = $("#fUrl").value.trim();
    if (type === "fill" || type === "select") blank.value = "";
    steps.push(blank);
    renderSteps();
  });

  /* ------------------------------------------------------------------ recording */
  $("#btnRecord").addEventListener("click", () => {
    const url = $("#fUrl").value.trim();
    if (!url) { toast("먼저 시작 URL을 입력해 주세요.", true); return; }
    $("#rUrl").value = url;
    $("#recordStatus").textContent = "대기 중 · [녹화 시작]을 누르세요.";
    openModal("recordModal");
  });

  $("#btnRecordStart").addEventListener("click", async () => {
    const url = $("#rUrl").value.trim();
    if (!url) { toast("시작 URL을 입력해 주세요.", true); return; }
    try {
      await api("/api/record/start", { method: "POST", body: { url, name: $("#fName").value } });
      pollRecord();
    } catch (err) {
      toast(err.message, true);
    }
  });

  $("#btnRecordCancel").addEventListener("click", async () => {
    try { await api("/api/record/cancel", { method: "POST" }); } catch (e) {}
  });

  function pollRecord() {
    clearInterval(recordPoll);
    recordPoll = setInterval(async () => {
      try {
        const r = await api("/api/record/status");
        const rec = r.record || {};
        const box = $("#recordStatus");
        if (rec.status === "starting") {
          box.innerHTML = '<span class="dot-live"></span>브라우저를 여는 중입니다…';
        } else if (rec.status === "recording") {
          box.innerHTML = `<span class="dot-live"></span>녹화 중 · ${rec.count || 0}단계<br><span class="hint">브라우저에서 동작을 마친 뒤 화면 왼쪽 아래 [저장]을 누르세요.</span>`;
        } else if (rec.status === "done") {
          box.textContent = `✅ ${rec.count}단계를 기록했습니다. 작업에 추가합니다.`;
          clearInterval(recordPoll);
          const incoming = (rec.steps || []).map((s) => JSON.parse(JSON.stringify(s)));
          steps = steps.concat(incoming);
          renderSteps();
          closeModal("recordModal");
          toast(`${incoming.length}개 단계를 작업에 추가했습니다.`);
          refresh();
        } else if (rec.status === "empty") {
          box.textContent = "기록된 동작이 없습니다. 브라우저에서 클릭/입력을 한 뒤 다시 시도해 주세요.";
          clearInterval(recordPoll);
        } else if (rec.status === "cancelled") {
          box.textContent = "녹화를 취소했습니다.";
          clearInterval(recordPoll);
        } else if (rec.status === "error") {
          box.textContent = "❌ " + (rec.message || "녹화 오류");
          clearInterval(recordPoll);
        }
      } catch (err) {
        console.error(err);
      }
    }, 1300);
  }

  /* ------------------------------------------------------------------ save task */
  $("#btnSaveTask").addEventListener("click", async () => {
    const name = $("#fName").value.trim();
    if (!name) { toast("작업 이름을 입력해 주세요.", true); $("#fName").focus(); return; }
    const payload = {
      name,
      startUrl: $("#fUrl").value.trim(),
      note: $("#fNote").value.trim(),
      mode,
      script: $("#fScript").value,
      waitFor: $("#fWaitFor").value.trim(),
      settleSeconds: Number($("#fSettle").value) || 20,
      steps: mode === "steps" ? collectSteps() : (editing ? editing.steps : []),
      windowMode: $("#fWindow").value,
      timeoutSeconds: Number($("#fTimeout").value) || 600,
      downloadDir: $("#fDownloadDir").value.trim(),
      waitForLogin: $("#fWaitLogin").checked,
      loginSelector: $("#fLoginSelector").value.trim(),
      loginUrl: $("#fLoginUrl").value.trim(),
      loginTimeoutMin: Number($("#fLoginTimeout").value) || 10,
      schedule: {
        type: $("#fScheduleType").value,
        time: $("#fScheduleTime").value || "09:00",
        days: $$("#fDays input:checked").map((b) => Number(b.value)),
        day: Number($("#fScheduleDay").value) || 1
      },
      enabled: $("#fEnabled").checked
    };
    if (mode === "steps" && !payload.steps.length) {
      if (!confirm("단계가 하나도 없습니다. 그래도 저장할까요? (나중에 녹화로 추가할 수 있습니다)")) return;
    }
    try {
      if (editing) await api(`/api/tasks/${editing.id}`, { method: "PUT", body: payload });
      else await api("/api/tasks", { method: "POST", body: payload });
      toast("저장했습니다.");
      closeModal("taskModal");
      refresh();
    } catch (err) {
      toast(err.message, true);
    }
  });

  $("#btnDeleteTask").addEventListener("click", async () => {
    if (!editing) return;
    if (!confirm(`'${editing.name}' 작업을 삭제할까요?`)) return;
    try {
      await api(`/api/tasks/${editing.id}`, { method: "DELETE" });
      toast("삭제했습니다.");
      closeModal("taskModal");
      refresh();
    } catch (err) { toast(err.message, true); }
  });

  $("#btnNew").addEventListener("click", () => openTask(null));

  /* ------------------------------------------------------------------ export / import */
  $("#btnExport").addEventListener("click", async () => {
    try {
      const res = await fetch("/api/export", { headers: { "X-Wony-Token": CFG.token } });
      if (!res.ok) throw new Error("내보내기 실패");
      const blob = await res.blob();
      const stamp = new Date();
      const name = `wony-tasks-${stamp.getFullYear()}${String(stamp.getMonth() + 1).padStart(2, "0")}${String(stamp.getDate()).padStart(2, "0")}.json`;
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 3000);
      toast("작업 목록을 내보냈습니다. 이 파일을 다른 PC에서 가져오기 하세요.");
    } catch (err) { toast(err.message, true); }
  });

  $("#importFile").addEventListener("change", async (ev) => {
    const file = ev.target.files && ev.target.files[0];
    ev.target.value = "";
    if (!file) return;
    try {
      const text = await file.text();
      const r = await api("/api/import", { method: "POST", raw: text });
      toast(r.message || "가져왔습니다.");
      refresh();
    } catch (err) { toast(err.message, true); }
  });

  /* ------------------------------------------------------------------ login browser */
  $("#btnLogin").addEventListener("click", () => {
    $("#lUrl").value = "";
    $("#loginStatus").textContent = "대기 중 · [브라우저 열기]를 누르세요.";
    openModal("loginModal");
  });

  $("#btnLoginOpen").addEventListener("click", async () => {
    try {
      const r = await api("/api/login/open", { method: "POST", body: { url: $("#lUrl").value.trim() } });
      $("#loginStatus").innerHTML = '<span class="dot-live"></span>' + esc(r.message || "로그인 후 창을 닫아 주세요.");
    } catch (err) {
      toast(err.message, true);
      $("#loginStatus").textContent = err.message;
    }
  });

  $("#btnLoginClose").addEventListener("click", async () => {
    try {
      await api("/api/login/close", { method: "POST" });
      toast("로그인 창을 닫습니다.");
    } catch (err) { toast(err.message, true); }
  });

  /* ------------------------------------------------------------------ settings */
  $("#btnSettings").addEventListener("click", () => {
    if (!STATE) return;
    const s = STATE.settings;
    $("#sAutostart").checked = !!s.autostart;
    $("#sDownloadDir").value = s.defaultDownloadDir || "";
    $("#sGrace").value = s.graceMinutes != null ? s.graceMinutes : 15;
    $("#sChannel").value = s.browserChannel || "auto";
    $("#sBrowser").textContent = (STATE.browser && STATE.browser.channel) || "아직 실행 안 함";
    $("#sProfile").textContent = STATE.profileDir;
    $("#sData").textContent = STATE.dataDir;
    $("#sVersion").textContent = STATE.version + " · " + (STATE.hostname || "");
    openModal("settingsModal");
  });

  $("#btnSaveSettings").addEventListener("click", async () => {
    try {
      await api("/api/settings", {
        method: "POST",
        body: {
          autostart: $("#sAutostart").checked,
          defaultDownloadDir: $("#sDownloadDir").value.trim(),
          graceMinutes: Number($("#sGrace").value) || 0,
          browserChannel: $("#sChannel").value
        }
      });
      toast("설정을 저장했습니다.");
      closeModal("settingsModal");
      refresh();
    } catch (err) { toast(err.message, true); }
  });

  $$("[data-open]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const which = btn.dataset.open;
      const r = await api("/api/open-folder", { method: "POST", body: { which } });
      if (!r.ok) toast("폴더를 열지 못했습니다: " + (r.path || ""), true);
    });
  });

  /* ------------------------------------------------------------------ quit / close */
  $("#btnQuit").addEventListener("click", async () => {
    if (!confirm("WonyAutoRunner를 종료할까요? 예약 실행도 함께 멈춥니다.")) return;
    try {
      await api("/api/quit", { method: "POST" });
      document.body.innerHTML = '<div style="padding:60px;text-align:center;font-family:Malgun Gothic"><h1>프로그램을 종료했습니다.</h1><p>이 창을 닫으셔도 됩니다. 다시 쓰시려면 바탕화면의 WonyAutoRunner를 실행하세요.</p></div>';
    } catch (err) { toast(err.message, true); }
  });

  document.addEventListener("click", (ev) => {
    const closer = ev.target.closest("[data-close]");
    if (closer) closeModal(closer.dataset.close);
    if (ev.target.classList.contains("modal")) ev.target.classList.add("hidden");
  });

  $("#btnRefresh").addEventListener("click", () => refresh());

  /* ------------------------------------------------------------------ start */
  refresh();
  setInterval(refresh, 3000);
})();
