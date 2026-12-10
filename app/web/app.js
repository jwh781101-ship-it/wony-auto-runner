/* WonyAutoRunner 대시보드 (v2) */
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

  /* ------------------------------------------------------------------ 단계 정의
   * 분류(6) → 동작 → 입력칸.
   */
  const STEP_DEFS = {
    launch_app: {
      cat: "app", label: "프로그램 실행", fields: [
        { key: "path", label: "프로그램 경로", ph: "C:\\Program Files\\...\\program.exe", wide: true },
        { key: "args", label: "실행 인자", ph: "(선택) --옵션 값" },
        { key: "cwd", label: "시작 폴더", ph: "(선택)" },
        { key: "wait", label: "끝날 때까지 기다림", type: "check" },
        { key: "waitSeconds", label: "대기(초)", type: "number", min: 1, max: 600 }
      ]
    },
    screen_click: {
      cat: "mouse", label: "화면 위치 클릭", fields: [
        { key: "x", label: "X", type: "number", min: 0 },
        { key: "y", label: "Y", type: "number", min: 0 },
        { key: "button", label: "클릭", type: "select", options: [["left", "좌클릭"], ["double", "더블클릭"], ["right", "우클릭"], ["middle", "휠클릭"]] },
        { key: "__pick", type: "pick" }
      ]
    },
    type_text: {
      cat: "keyboard", label: "키보드 입력 (텍스트)", fields: [
        { key: "text", label: "입력할 글자", ph: "예: 홍길동", wide: true },
        { key: "secretRef", label: "비밀번호 이름", ph: "예: kb_account_pw", list: "secretNames" },
        { key: "intervalMs", label: "글자 간격(ms)", type: "number", min: 0, max: 1000 }
      ]
    },
    key_press: {
      cat: "keyboard", label: "특수키 · 단축키", fields: [
        { key: "keys", label: "키", ph: "Enter / Tab / Ctrl+S / Alt+F4", wide: true }
      ]
    },
    open_url: {
      cat: "web", label: "현재 브라우저에서 주소 열기", fields: [
        { key: "url", label: "주소", ph: "https://obank.kbstar.com", wide: true },
        { key: "mode", label: "여는 곳", type: "select", options: [["current", "지금 쓰는 크롬/엣지"], ["default", "기본 브라우저"]] },
        { key: "keepCurrentPage", label: "같은 사이트 탭 재사용(세션 유지)", type: "check" }
      ]
    },
    download_url: {
      cat: "web", label: "파일 직접 다운로드", fields: [
        { key: "url", label: "파일 주소", ph: "https://.../report.xlsx", wide: true },
        { key: "filename", label: "저장 이름", ph: "(비우면 원래 이름)" },
        { key: "dir", label: "저장 폴더", ph: "(비우면 작업 폴더)" }
      ]
    },
    browser_bookmark: {
      cat: "browser", label: "북마크 실행 (이름으로)", fields: [
        { key: "title", label: "북마크 이름", ph: "예: 카카오 상담 백업", list: "bookmarkTitles", wide: true },
        { key: "url", label: "실행할 페이지", ph: "(비우면 지금 보고 있는 탭)" },
        { key: "waitDoneMs", label: "완료 대기(ms)", type: "number", min: 0, max: 900000 }
      ]
    },
    browser_steps: {
      cat: "browser", label: "현재 브라우저 단계 (녹화)", fields: [
        { key: "startUrl", label: "시작 주소", ph: "(비우면 작업 시작 URL)" },
        { key: "keepCurrentPage", label: "같은 사이트 탭에서 주소 이동 없이(은행)", type: "check" },
        { key: "timeoutSeconds", label: "제한(초)", type: "number", min: 10, max: 7200 },
        { key: "__record", type: "record" }
      ]
    },
    wait_for_login: {
      cat: "browser", label: "로그인 대기 (직접 인증)", fields: [
        { key: "timeoutMin", label: "최대 대기(분)", type: "number", min: 1, max: 60 },
        { key: "selector", label: "완료 요소 선택자", ph: "(선택) #gnb .user-name" },
        { key: "url", label: "로그인 완료 URL 조각", ph: "(선택) /main.do" }
      ]
    },
    wait: {
      cat: "wait", label: "대기", fields: [{ key: "ms", label: "대기(밀리초)", type: "number", min: 0, max: 600000 }]
    },
    /* 녹화로 들어오는 기존 웹 단계 */
    click: { cat: "browser", label: "클릭 (녹화)", fields: [{ key: "selector", label: "선택자", wide: true }, { key: "pauseAfterMs", label: "후 대기(ms)", type: "number" }] },
    fill: { cat: "browser", label: "입력 (녹화)", fields: [{ key: "selector", label: "선택자", wide: true }, { key: "value", label: "값" }, { key: "secret", label: "값 가리기", type: "check" }] },
    press: { cat: "browser", label: "키 (녹화)", fields: [{ key: "selector", label: "선택자" }, { key: "key", label: "키" }] },
    select: { cat: "browser", label: "선택 (녹화)", fields: [{ key: "selector", label: "선택자" }, { key: "value", label: "값" }] },
    goto: { cat: "browser", label: "페이지 이동 (녹화)", fields: [{ key: "url", label: "주소", wide: true }] },
    waitFor: { cat: "browser", label: "요소 기다리기 (녹화)", fields: [{ key: "selector", label: "선택자", wide: true }, { key: "timeoutMs", label: "제한(ms)", type: "number" }] },
    scroll: { cat: "browser", label: "스크롤 (녹화)", fields: [{ key: "selector", label: "선택자" }, { key: "amount", label: "픽셀", type: "number" }] },
    screenshot: { cat: "browser", label: "화면 캡처 (녹화)", fields: [] }
  };

  const CATEGORIES = [
    { id: "app", name: "🖥 프로그램 실행", types: ["launch_app"] },
    { id: "mouse", name: "🖱️ 화면 위치 클릭", types: ["screen_click"] },
    { id: "keyboard", name: "⌨️ 키보드 입력", types: ["type_text", "key_press"] },
    { id: "web", name: "🌐 웹 열기 / 파일 다운로드", types: ["open_url", "download_url"] },
    { id: "browser", name: "🧩 현재 브라우저 작업 (확장)", types: ["browser_bookmark", "browser_steps", "wait_for_login", "click", "fill", "press", "select", "goto", "waitFor", "scroll"] },
    { id: "wait", name: "⏳ 대기", types: ["wait"] }
  ];

  let STATE = null;
  let editing = null;
  let steps = [];
  let mode = "steps";
  let recordPoll = null;
  let recordTarget = null;
  let secrets = [];
  let bookmarks = [];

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
    const bridge = st.bridge || {};
    const bchip = $("#bridgeChip");
    if (!bridge.enabledSetting) {
      bchip.textContent = "확장 연결 꺼짐";
      bchip.className = "chip off";
    } else if (bridge.extensionConnected) {
      bchip.textContent = "확장 연결됨";
      bchip.className = "chip bridge on";
      bchip.title = `${bridge.address} · ${(bridge.extension && bridge.extension.version) || ""}`;
    } else {
      bchip.textContent = "확장 대기";
      bchip.className = "chip bridge";
      bchip.title = (bridge.address || "") + " — 크롬/엣지에서 WonyAutoExtension 을 켜세요.";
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
      el.innerHTML = "⚠️ 새 창 실행용 브라우저를 찾지 못했습니다. Microsoft Edge 또는 Google Chrome 설치를 확인해 주세요.<br><span class='hint'>" +
        esc(browser.error || "") + "</span>";
      return;
    }
    const bridge = st.bridge || {};
    if (bridge.enabledSetting && !bridge.extensionConnected) {
      el.className = "banner info";
      el.innerHTML = "🧩 브라우저 확장(WonyAutoExtension)이 아직 연결되지 않았습니다. 크롬·엣지에서 확장을 켜고, 확장 옵션의 <b>PC 프로그램 연결</b> 포트를 " +
        esc(String(bridge.configuredPort || 17891)) + " 로 맞춰 주세요. 확장 없이도 ‘새 창’ 방식(기존 웹 단계)은 동작합니다.";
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
        sub.textContent = "🧩 템플릿으로 시작하거나 [+ 새 작업] 으로 첫 작업을 만들어 보세요.";
      } else {
        title.textContent = "대기 중";
        sub.textContent = "예약이 꺼져 있거나 수동 실행만 하는 작업입니다.";
      }
      actions.innerHTML = '<button class="btn tiny ghost" id="btnNowNew">+ 새 작업</button>';
      const b = $("#btnNowNew");
      if (b) b.onclick = () => openTask(null);
    }
  }

  function stepTypeBadge(task) {
    const counts = {};
    for (const s of task.steps || []) {
      const def = STEP_DEFS[s.type] || { cat: "browser", label: s.type };
      counts[def.cat] = (counts[def.cat] || 0) + 1;
    }
    const names = { app: "프로그램", mouse: "클릭", keyboard: "키보드", web: "웹", browser: "브라우저", wait: "대기" };
    return Object.keys(counts).map((k) => `${names[k] || k} ${counts[k]}`).join(" · ");
  }

  function renderTasks(st) {
    const list = $("#taskList");
    if (!st.tasks.length) {
      list.innerHTML = '<div class="empty">아직 작업이 없습니다.<br>🧩 템플릿에서 KB국민은행 조회·카카오 백업으로 시작해 보세요.</div>';
      return;
    }
    list.innerHTML = st.tasks.map((task) => {
      const last = task.lastRun;
      const loginFlag = task.waitForLogin || (task.steps || []).some((s) => s.type === "wait_for_login");
      const badges = [
        `<span class="badge blue">${esc(task.scheduleText)}</span>`,
        `<span class="badge gray">${esc(MODE_LABEL[task.mode] || task.mode)}</span>`
      ];
      if (loginFlag) badges.push('<span class="badge violet">로그인 대기</span>');
      if (task.steps && task.steps.length) badges.push(`<span class="badge green">${esc(stepTypeBadge(task))}</span>`);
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
    renderSteps();
    openModal("taskModal");
  }

  function setMode(next) {
    mode = next;
    $$(".seg-btn[data-mode]").forEach((btn) => btn.classList.toggle("active", btn.dataset.mode === next));
    $("#stepsPane").classList.toggle("hidden", next !== "steps");
    $("#scriptPane").classList.toggle("hidden", next !== "script");
    $("#modeHint").textContent = next === "steps"
      ? "분류별 단계를 순서대로 실행합니다. 브라우저 단계는 지금 쓰는 크롬/엣지 탭에서 실행됩니다."
      : "북마클릿 코드나 자바스크립트를 새 창에서 실행합니다. 카카오 상담 백업처럼 완료 결과를 남기는 코드에 좋습니다.";
  }

  $$(".seg-btn[data-mode]").forEach((btn) => {
    btn.addEventListener("click", () => setMode(btn.dataset.mode));
  });

  function toggleScheduleFields() {
    const type = $("#fScheduleType").value;
    $("#scheduleTimeField").classList.toggle("hidden", type === "manual");
    $("#scheduleDaysField").classList.toggle("hidden", type !== "weekly");
    $("#scheduleDayField").classList.toggle("hidden", type !== "monthly");
  }
  $("#fScheduleType").addEventListener("change", toggleScheduleFields);

  /* ------------------------------------------------------------------ step builder */
  function fillCategorySelect() {
    const cat = $("#addCategory");
    if (!cat) return;
    cat.innerHTML = CATEGORIES.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("");
    fillTypeSelect();
  }

  function fillTypeSelect() {
    const catId = $("#addCategory").value;
    const category = CATEGORIES.find((c) => c.id === catId) || CATEGORIES[0];
    $("#addType").innerHTML = category.types
      .map((type) => `<option value="${type}">${esc((STEP_DEFS[type] || {}).label || type)}</option>`)
      .join("");
  }

  $("#addCategory").addEventListener("change", fillTypeSelect);

  function defaultValue(key, type) {
    if (key === "waitSeconds") return 20;
    if (key === "intervalMs") return 12;
    if (key === "waitDoneMs") return 0;
    if (key === "timeoutSeconds") return 600;
    if (key === "timeoutMin") return 10;
    if (key === "ms") return 2000;
    if (key === "amount") return 600;
    if (key === "x" || key === "y") return 0;
    if (key === "keys") return "Enter";
    if (key === "button" || key === "mode") return type === "mode" ? "current" : "left";
    if (key === "keepCurrentPage") return true;
    return "";
  }

  function blankStep(type) {
    const step = { type, description: (STEP_DEFS[type] || {}).label || type, enabled: true };
    for (const field of (STEP_DEFS[type] || {}).fields || []) {
      if (field.key.startsWith("__")) continue;
      step[field.key] = defaultValue(field.key, field.type);
    }
    if (type === "browser_steps") step.steps = [];
    if (type === "wait_for_login") step.timeoutMs = 600000;
    if (type === "open_url") step.url = $("#fUrl").value.trim();
    if (type === "browser_steps") step.startUrl = $("#fUrl").value.trim();
    return step;
  }

  function fieldInput(step, index, field) {
    const value = step[field.key] != null ? step[field.key] : defaultValue(field.key, field.type);
    const attrs = `data-field="${esc(field.key)}" data-index="${index}"`;
    if (field.type === "check") {
      return `<label class="mini-check"><input type="checkbox" ${attrs} ${value ? "checked" : ""}> ${esc(field.label)}</label>`;
    }
    if (field.type === "select") {
      return `<label class="mini-field"><span>${esc(field.label)}</span>
        <select ${attrs}>${field.options.map(([v, l]) => `<option value="${esc(v)}" ${String(value) === String(v) ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></label>`;
    }
    if (field.type === "number") {
      return `<label class="mini-field narrow"><span>${esc(field.label)}</span>
        <input type="number" ${attrs} value="${esc(value)}" ${field.min != null ? `min="${field.min}"` : ""} ${field.max != null ? `max="${field.max}"` : ""}></label>`;
    }
    if (field.type === "pick") {
      return `<button type="button" class="btn tiny accent pick" data-pick="${index}">🖱️ 마우스 위치 찍기 (3초)</button>`;
    }
    if (field.type === "record") {
      return `<button type="button" class="btn tiny accent" data-record-step="${index}">🎬 녹화로 채우기</button>
              <button type="button" class="btn tiny ghost" data-clear-step="${index}">비우기</button>`;
    }
    return `<label class="mini-field ${field.wide ? "wide" : ""}"><span>${esc(field.label)}</span>
      <input type="text" ${attrs} value="${esc(value)}" placeholder="${esc(field.ph || "")}" ${field.list ? `list="${esc(field.list)}"` : ""} autocomplete="off"></label>`;
  }

  function subStepsSummary(step) {
    const subs = step.steps || [];
    if (!subs.length) return '<div class="sub-steps empty">녹화된 단계가 없습니다. [🎬 녹화로 채우기]를 누르세요.</div>';
    return `<div class="sub-steps">${subs.map((s, i) => `<span class="sub-chip">${i + 1}. ${esc((STEP_DEFS[s.type] || {}).label || s.type)} ${esc(s.selector || s.url || s.title || "")}</span>`).join("")}</div>`;
  }

  function renderSteps() {
    const box = $("#stepsList");
    if (!steps.length) {
      box.innerHTML = '<p class="muted" style="padding:8px 2px">단계가 없습니다. 위에서 분류를 고르고 [+ 단계 추가]를 누르거나, 아래 [🎬 녹화하기]로 기록하세요.</p>';
      return;
    }
    box.innerHTML = steps.map((step, i) => {
      const def = STEP_DEFS[step.type] || { label: step.type, cat: "browser", fields: [] };
      const category = CATEGORIES.find((c) => c.id === def.cat) || CATEGORIES[4];
      const fields = def.fields.filter((f) => f.type !== "record").map((f) => fieldInput(step, i, f)).join("");
      const extra = step.type === "browser_steps" ? subStepsSummary(step) : "";
      const recordBtn = (def.fields || []).some((f) => f.type === "record")
        ? `<div class="step-extra">${fieldInput(step, i, { key: "__record", type: "record" })}</div>` : "";
      const frameTag = (step.frameUrl || step.frameSelector) ? '<span class="frame-tag">iframe</span>' : "";
      return `
      <div class="step-card ${step.enabled === false ? "off" : ""}" data-index="${i}" data-type="${esc(step.type)}">
        <div class="step-head">
          <span class="step-num">${i + 1}</span>
          <span class="step-cat">${esc(category.name)}</span>
          <span class="step-kind">${esc(def.label)}</span>
          ${frameTag}
          <label class="mini-check"><input type="checkbox" data-field="enabled" data-index="${i}" ${step.enabled === false ? "" : "checked"}> 실행</label>
          <span class="spacer"></span>
          <button class="icon" data-move="up" data-index="${i}" title="위로">↑</button>
          <button class="icon" data-move="down" data-index="${i}" title="아래로">↓</button>
          <button class="icon" data-move="del" data-index="${i}" title="삭제">✕</button>
        </div>
        <div class="step-fields">${fields}${recordBtn}</div>
        ${extra}
      </div>`;
    }).join("");
  }

  function collectStep(index) {
    const row = $(`#stepsList .step-card[data-index="${index}"]`);
    const prev = steps[index] ? JSON.parse(JSON.stringify(steps[index])) : {};
    if (!row) return prev;
    const out = { ...prev, type: row.dataset.type };
    $$("[data-field]", row).forEach((input) => {
      const key = input.dataset.field;
      if (!key) return;
      if (input.type === "checkbox") out[key] = input.checked;
      else if (input.type === "number") out[key] = Number(input.value) || 0;
      else out[key] = input.value;
    });
    if (out.type === "wait_for_login") {
      const minutes = Number(out.timeoutMin) || 10;
      out.timeoutMs = Math.min(3600000, Math.max(30000, minutes * 60000));
    }
    return out;
  }

  function collectSteps() {
    const rows = $$("#stepsList .step-card");
    return rows.map((row) => collectStep(Number(row.dataset.index)));
  }

  $("#btnAddStep").addEventListener("click", () => {
    steps = collectSteps();
    const type = $("#addType").value;
    steps.push(blankStep(type));
    renderSteps();
  });

  $("#stepsList").addEventListener("click", (ev) => {
    const moveBtn = ev.target.closest("[data-move]");
    if (moveBtn) {
      const index = Number(moveBtn.dataset.index);
      const action = moveBtn.dataset.move;
      steps = collectSteps();
      if (action === "del") steps.splice(index, 1);
      else if (action === "up" && index > 0) [steps[index - 1], steps[index]] = [steps[index], steps[index - 1]];
      else if (action === "down" && index < steps.length - 1) [steps[index + 1], steps[index]] = [steps[index], steps[index + 1]];
      else return;
      renderSteps();
      return;
    }
    const pick = ev.target.closest("[data-pick]");
    if (pick) { startPointerPick(Number(pick.dataset.pick), pick); return; }
    const rec = ev.target.closest("[data-record-step]");
    if (rec) { openRecord(Number(rec.dataset.recordStep)); return; }
    const clear = ev.target.closest("[data-clear-step]");
    if (clear) {
      const index = Number(clear.dataset.clearStep);
      steps = collectSteps();
      steps[index].steps = [];
      renderSteps();
      toast("이 단계의 녹화 내용을 비웠습니다.");
    }
  });

  /* 마우스 위치 찍기: 3초 카운트다운 뒤 현재 커서 좌표를 그 단계에 채운다 */
  function startPointerPick(index, button) {
    let left = 3;
    steps = collectSteps();
    button.disabled = true;
    button.textContent = `3초 뒤 위치를 찍습니다… (${left})`;
    const tick = setInterval(async () => {
      left -= 1;
      if (left > 0) {
        button.textContent = `3초 뒤 위치를 찍습니다… (${left})`;
        return;
      }
      clearInterval(tick);
      button.textContent = "위치 읽는 중…";
      try {
        const pos = await api("/api/pointer");
        if (!pos.ok) {
          toast(pos.message || "마우스 위치를 읽지 못했습니다. Windows PC 에서 사용해 주세요.", true);
          button.disabled = false;
          button.textContent = "🖱️ 마우스 위치 찍기 (3초)";
          return;
        }
        steps[index].x = pos.x;
        steps[index].y = pos.y;
        renderSteps();
        toast(`좌표 (${pos.x}, ${pos.y}) 를 넣었습니다.`);
      } catch (err) {
        toast(err.message, true);
        button.disabled = false;
        button.textContent = "🖱️ 마우스 위치 찍기 (3초)";
      }
    }, 1000);
  }

  /* ------------------------------------------------------------------ templates */
  $("#btnTemplates").addEventListener("click", () => {
    const list = (STATE && STATE.templates) || [];
    $("#templateList").innerHTML = list.map((t) => `
      <div class="template-card">
        <div>
          <div class="template-name">${esc(t.name)}</div>
          <div class="template-desc">${esc(t.description)}</div>
          <div class="muted">${t.steps}개 단계 · 빈칸은 만든 뒤 채우세요</div>
        </div>
        <button class="btn tiny primary" data-template="${esc(t.id)}">만들기</button>
      </div>`).join("") || '<p class="muted">템플릿이 없습니다.</p>';
    openModal("templateModal");
  });

  $("#templateList").addEventListener("click", async (ev) => {
    const btn = ev.target.closest("[data-template]");
    if (!btn) return;
    btn.disabled = true;
    try {
      const r = await api(`/api/templates/${btn.dataset.template}`, { method: "POST" });
      toast(`템플릿으로 작업을 만들었습니다: ${r.task.name}`);
      closeModal("templateModal");
      await refresh();
      const task = STATE.tasks.find((t) => t.id === r.task.id);
      if (task) openTask(task);
    } catch (err) {
      toast(err.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  /* ------------------------------------------------------------------ recording */
  $("#btnRecord").addEventListener("click", () => openRecord(null));

  function openRecord(targetIndex) {
    const url = (targetIndex != null && steps[targetIndex] && steps[targetIndex].startUrl) || $("#fUrl").value.trim();
    recordTarget = targetIndex;
    $("#rUrl").value = url || "";
    $("#recordTargetHint").textContent = targetIndex != null
      ? `${targetIndex + 1}번 단계(현재 브라우저 단계)에 기록합니다. 브라우저에서 클릭·입력하고 왼쪽 아래 [저장]을 누르세요.`
      : "브라우저가 열리면 평소처럼 클릭·입력하고, 화면 왼쪽 아래 [저장]을 누르면 단계로 들어옵니다.";
    $("#recordStatus").textContent = "대기 중 · [녹화 시작]을 누르세요.";
    openModal("recordModal");
  }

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
          box.textContent = `✅ ${rec.count}단계를 기록했습니다.`;
          clearInterval(recordPoll);
          const incoming = (rec.steps || []).map((s) => JSON.parse(JSON.stringify(s)));
          steps = collectSteps();
          if (recordTarget != null && steps[recordTarget] && steps[recordTarget].type === "browser_steps") {
            steps[recordTarget].steps = incoming;
          } else {
            steps = steps.concat(incoming);
          }
          recordTarget = null;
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
      schedule: {
        type: $("#fScheduleType").value,
        time: $("#fScheduleTime").value || "09:00",
        days: $$("#fDays input:checked").map((b) => Number(b.value)),
        day: Number($("#fScheduleDay").value) || 1
      },
      enabled: $("#fEnabled").checked
    };
    if (mode === "steps" && !payload.steps.length) {
      if (!confirm("단계가 하나도 없습니다. 그래도 저장할까요? (나중에 추가할 수 있습니다)")) return;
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
      toast("작업 목록을 내보냈습니다. (비밀번호 값은 빠지고 이름만 들어갑니다)");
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
    $("#sBridge").checked = s.bridgeEnabled !== false;
    $("#sBridgePort").value = s.bridgePort || 17891;
    $("#sBrowser").textContent = (STATE.browser && STATE.browser.channel) || "아직 실행 안 함";
    $("#sProfile").textContent = STATE.profileDir;
    $("#sData").textContent = STATE.dataDir;
    $("#sVersion").textContent = STATE.version + " · " + (STATE.hostname || "");
    renderBridgeStatus();
    renderSecrets();
    openModal("settingsModal");
  });

  function renderBridgeStatus(extra) {
    const box = $("#sBridgeStatus");
    if (!box) return;
    const bridge = (extra && extra.bridge) || (STATE && STATE.bridge) || {};
    if (!bridge.enabledSetting) {
      box.textContent = "꺼짐 (확장 명령을 받지 않습니다)";
      box.className = "muted";
      return;
    }
    if (bridge.extensionConnected) {
      const ext = bridge.extension || {};
      box.textContent = `연결됨 · ${bridge.address} · 확장 v${ext.version || "?"}`;
      box.className = "bridge-ok";
    } else {
      box.textContent = `대기 중 · ${bridge.address || ""}` + (bridge.error ? ` (${bridge.error})` : "");
      box.className = "muted";
    }
  }

  $("#btnBridgeTest").addEventListener("click", async () => {
    const box = $("#sBridgeStatus");
    box.textContent = "확인 중…";
    try {
      const r = await api("/api/bridge/test", { method: "POST" });
      box.textContent = `연결됨 · ${(r.bridge && r.bridge.address) || ""} · 확장 v${(r.bridge && r.bridge.extension && r.bridge.extension.version) || "?"}`;
      box.className = "bridge-ok";
      toast(r.message || "확장이 연결되어 있습니다.");
    } catch (err) {
      box.textContent = err.message;
      box.className = "bad";
      toast(err.message, true);
    }
  });

  $("#btnSaveSettings").addEventListener("click", async () => {
    try {
      const r = await api("/api/settings", {
        method: "POST",
        body: {
          autostart: $("#sAutostart").checked,
          defaultDownloadDir: $("#sDownloadDir").value.trim(),
          graceMinutes: Number($("#sGrace").value) || 0,
          browserChannel: $("#sChannel").value,
          bridgeEnabled: $("#sBridge").checked,
          bridgePort: Number($("#sBridgePort").value) || 17891
        }
      });
      toast("설정을 저장했습니다.");
      closeModal("settingsModal");
      await refresh();
      if (r.bridge) renderBridgeStatus({ bridge: { ...STATE.bridge, ...r.bridge, enabledSetting: STATE.settings.bridgeEnabled } });
    } catch (err) { toast(err.message, true); }
  });

  /* 비밀번호 보관함 */
  async function loadSecrets() {
    try {
      const r = await api("/api/secrets");
      secrets = r.items || [];
    } catch (e) {
      secrets = [];
    }
    fillSecretDatalist();
    return secrets;
  }

  function fillSecretDatalist() {
    let list = $("#secretNames");
    if (!list) {
      list = document.createElement("datalist");
      list.id = "secretNames";
      document.body.appendChild(list);
    }
    list.innerHTML = secrets.map((s) => `<option value="${esc(s.name)}">${s.hasValue ? "등록됨" : "비어 있음"}</option>`).join("");
  }

  function renderSecrets() {
    const box = $("#secretList");
    if (!box) return;
    if (!secrets.length) {
      box.innerHTML = '<p class="muted" style="margin:4px 0">등록된 비밀번호가 없습니다.</p>';
      return;
    }
    box.innerHTML = secrets.map((s) => `
      <div class="secret-row">
        <code>${esc(s.name)}</code>
        <span class="muted">${s.hasValue ? "등록됨 · " + esc(s.mode || "") : "비어 있음"}</span>
        <button class="btn tiny danger" data-secret-del="${esc(s.name)}">삭제</button>
      </div>`).join("");
  }

  $("#secretList").addEventListener("click", async (ev) => {
    const btn = ev.target.closest("[data-secret-del]");
    if (!btn) return;
    if (!confirm(`'${btn.dataset.secretDel}' 비밀번호를 삭제할까요?`)) return;
    try {
      await api(`/api/secrets/${encodeURIComponent(btn.dataset.secretDel)}`, { method: "DELETE" });
      await loadSecrets();
      renderSecrets();
      toast("삭제했습니다.");
    } catch (err) { toast(err.message, true); }
  });

  $("#btnSaveSecret").addEventListener("click", async () => {
    const name = $("#secretName").value.trim();
    const value = $("#secretValue").value;
    if (!name || !value) { toast("이름과 값을 모두 입력해 주세요.", true); return; }
    try {
      await api("/api/secrets", { method: "POST", body: { name, value } });
      $("#secretValue").value = "";
      await loadSecrets();
      renderSecrets();
      toast(`'${name}' 을 등록했습니다.`);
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
  fillCategorySelect();
  loadSecrets();
  refresh();
  setInterval(refresh, 3000);
  setInterval(() => {
    if (!$("#settingsModal").classList.contains("hidden")) renderBridgeStatus();
  }, 4000);
})();
