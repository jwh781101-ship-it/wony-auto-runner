/* WonyAutoRunner v3 — 대시보드 */
'use strict';

const { token, version, port } = window.__WONY__;
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const META = {
  open_url: { icon: '🌐', label: '주소 열기' },
  focus_window: { icon: '🪟', label: '창 앞으로' },
  screen_click: { icon: '🖱️', label: '화면 클릭' },
  mouse_scroll: { icon: '📜', label: '마우스 스크롤' },
  type_text: { icon: '⌨️', label: '글자 입력' },
  key_press: { icon: '⏎', label: '키 입력' },
  wait: { icon: '⏳', label: '기다리기' },
  pause: { icon: '⏸️', label: '직접 조작 기다리기' },
  launch_app: { icon: '🖥', label: '프로그램 실행' },
  download_url: { icon: '💾', label: '파일 내려받기' },
};
const DAYS = ['월', '화', '수', '목', '금', '토', '일'];

const S = {
  data: null,
  editingId: null,
  editor: null,
  editorDirty: false,
  windows: [],
  profiles: [],
  profilesMessage: '',
  polling: false,
  picking: false,
  toastTimer: null,
  recorder: null,
  recording: false,
  recordSession: 0,
  recordHandled: 0,
  recordAppend: false,
  stepRunTaskId: null,
  pickDelay: 3,
};

/* 바깥(backdrop)을 눌렀을 때 닫히는 모달은 사용법 하나뿐이다.
   편집·설정·녹화 창은 작업 내용을 잃지 않도록 바깥 클릭으로 닫지 않는다. */
const BACKDROP_CLOSE = new Set(['howModal']);

/* ------------------------------------------------------------ helpers */
function esc(value) {
  return String(value == null ? '' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}
function clone(obj) { return JSON.parse(JSON.stringify(obj)); }
function sleep(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }
function basename(path) { return String(path || '').split(/[\\/]/).pop() || ''; }
function hostOf(url) {
  try { return new URL(url).host.replace(/^www\./, ''); } catch (_e) { return String(url || ''); }
}
/* 위치 찍기 전 기다리는 시간 — 화면 보며 마우스를 옮길 시간을 고른다. */
const PICK_DELAYS = [3, 5, 10, 15, 30];
function pickDelaySelect() {
  return `<label class="small">대기 <select data-pick-delay aria-label="위치 찍기 대기 시간">${PICK_DELAYS.map((n) => `<option value="${n}" ${S.pickDelay === n ? 'selected' : ''}>${n}초</option>`).join('')}</select></label>`;
}

function secondsText(ms) {
  const value = (Number(ms) || 0) / 1000;
  return `${Number.isInteger(value) ? value : value.toFixed(1)}초`;
}
function minutesText(sec) {
  const value = (Number(sec) || 0) / 60;
  return `${Number.isInteger(value) ? value : value.toFixed(1)}분`;
}
function timeAgo(iso) {
  if (!iso) return '-';
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return '-';
  const diff = Math.max(0, Date.now() - then) / 1000;
  if (diff < 30) return '방금';
  if (diff < 3600) return `${Math.floor(diff / 60)}분 전`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}시간 전`;
  return `${Math.floor(diff / 86400)}일 전`;
}
function clockOf(iso) {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  return `${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')} ${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`;
}
function toast(message, kind = '') {
  const el = $('#toast');
  el.textContent = message;
  el.className = `toast ${kind}`.trim();
  clearTimeout(S.toastTimer);
  S.toastTimer = setTimeout(() => el.classList.add('hidden'), 3600);
}

/* 편집 창에서 값을 하나라도 바꿨으면 true — 닫기 전에 한 번 물어 본다. */
function markDirty() {
  if (S.editor) S.editorDirty = true;
}

async function api(path, options = {}) {
  const opts = { method: options.method || 'GET', headers: { 'X-Wony-Token': token } };
  if (options.body !== undefined) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(options.body);
  }
  if (options.raw !== undefined) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = options.raw;
  }
  const res = await fetch(path, opts);
  let data = {};
  try { data = await res.json(); } catch (_e) { data = {}; }
  if (res.status === 401) {
    toast('대시보드를 새로 열어 주세요. (보안 토큰 만료)', 'err');
    throw new Error('unauthorized');
  }
  if (!res.ok) {
    const message = data.message || `요청이 실패했습니다 (${res.status})`;
    if (!data.ok) throw new Error(message);
  }
  return data;
}

function stepSummary(step) {
  switch (step.type) {
    case 'open_url': {
      if (!step.url) return '주소를 적어 주세요';
      return step.browser && step.browser !== 'auto'
        ? `${hostOf(step.url)} · ${browserLabel(step.browser)} ${step.profileName || step.profile || '기본 프로필'}`
        : hostOf(step.url);
    }
    case 'focus_window': return step.window ? `${step.window}${step.maximize ? ' · 최대화' : ''}` : '창을 골라 주세요';
    case 'screen_click': return (Number(step.x) || 0) === 0 && (Number(step.y) || 0) === 0
      ? '위치를 찍어 주세요' : `(${step.x}, ${step.y})`;
    case 'mouse_scroll': {
      const clicks = step.clicks !== undefined && step.clicks !== null
        ? Number(step.clicks)
        : (step.delta ? Math.round(Number(step.delta) / 120) : -3);
      const dir = clicks < 0 ? `아래로 ${Math.abs(clicks)}칸` : `위로 ${clicks}칸`;
      return (Number(step.x) || 0) !== 0 || (Number(step.y) || 0) !== 0
        ? `(${step.x}, ${step.y})에서 ${dir}`
        : dir;
    }
    case 'type_text': {
      if (step.secretRef) return `🔒 ${step.secretRef}`;
      const text = String(step.text || '');
      return text ? (text.length > 18 ? text.slice(0, 18) + '…' : text) : '글자를 적어 주세요';
    }
    case 'key_press': return step.keys || 'Enter';
    case 'wait': return secondsText(step.ms);
    case 'pause': return '계속하기를 기다림';
    case 'launch_app': return basename(step.path) || '프로그램을 골라 주세요';
    case 'download_url': return step.filename || hostOf(step.url);
    default: return META[step.type]?.label || step.type;
  }
}

function browserLabel(browser) {
  if (browser === 'chrome') return 'Chrome';
  if (browser === 'edge') return 'Edge';
  return '기본 브라우저';
}

function profileValue(step) {
  if (!step.browser || step.browser === 'auto') return 'auto';
  return `${step.browser}|${step.profile || ''}`;
}

function browserOptions(step) {
  const list = S.profiles || [];
  const current = profileValue(step);
  const seen = new Set(['auto']);
  let html = `<option value="auto" ${current === 'auto' ? 'selected' : ''}>기본 브라우저 (자동) — 지금 쓰는 브라우저</option>`;
  ['chrome', 'edge'].forEach((browser) => {
    const items = list.filter((item) => item.browser === browser);
    const baseValue = `${browser}|`;
    seen.add(baseValue);
    html += `<optgroup label="${browserLabel(browser)}">`;
    html += `<option value="${baseValue}" ${current === baseValue ? 'selected' : ''}>${browserLabel(browser)} (새 탭 / 기본)</option>`;
    items.forEach((item) => {
      seen.add(item.value);
      html += `<option value="${esc(item.value)}" ${current === item.value ? 'selected' : ''}>${esc(browserLabel(browser))} — ${esc(item.label)}</option>`;
    });
    html += '</optgroup>';
  });
  if (!seen.has(current)) {
    const browser = current.split('|')[0];
    html += `<option value="${esc(current)}" selected>${esc(browserLabel(browser))} — ${esc(step.profileName || step.profile || '저장된 프로필')}</option>`;
  }
  return html;
}

function browserHint(step) {
  const browser = step.browser || 'auto';
  if (browser === 'auto') return '지금 쓰는 기본 브라우저에 새 탭으로 열립니다. 로그인은 그대로 유지돼요.';
  const name = browserLabel(browser);
  const who = step.profileName || step.profile;
  const base = who
    ? `이 ${name} 창에 새 탭으로 열립니다. 이미 켜 둔 프로필이면 그 창에, 꺼 두었으면 새로 띄웁니다.`
    : `${name}를 프로필 지정 없이 엽니다(보통 마지막에 쓰던 프로필). 다른 계정이면 위에서 프로필을 골라 주세요.`;
  const profiles = S.profiles || [];
  if (profiles.length) return base;
  if (S.profilesMessage) return `${base} (프로필 목록: ${S.profilesMessage})`;
  return base;
}

function statusIcon(status) {
  if (status === 'success') return '<span class="dot-ok">●</span>';
  if (status === 'error') return '<span class="dot-fail">●</span>';
  if (status === 'stopped') return '<span class="dot-stop">●</span>';
  return '<span>○</span>';
}

/* ------------------------------------------------------------ boot */
document.addEventListener('DOMContentLoaded', init);

async function init() {
  bindStatic();
  await refresh(true);
  setInterval(refresh, 2000);
}

function bindStatic() {
  $('#btnNew').onclick = () => openEditor(null);
  $('#btnNew2').onclick = () => openEditor(null);
  $('#btnNew3').onclick = () => openEditor(null);
  $('#btnRecord').onclick = () => openRecord(false);
  $('#btnRecord2').onclick = () => openRecord(false);
  $('#btnRecordAdd').onclick = () => openRecord(true);
  $('#btnRecordEmpty').onclick = () => openRecord(true);
  $('#btnRecordPalette').onclick = () => openRecord(true);
  $('#btnStartRecord').onclick = startRecording;
  $('#btnStopRecord').onclick = stopRecording;
  $('#btnHow').onclick = () => openModal('howModal');
  $('#btnHow2').onclick = () => openModal('howModal');
  $('#btnSettings').onclick = openSettings;
  $('#btnQuit').onclick = quitApp;
  $('#btnRefresh').onclick = () => refresh(true);
  $('#btnStop').onclick = stopRun;
  $('#btnContinue').onclick = continueRun;
  $('#btnExport').onclick = openExportModal;
  $('#btnExportAllCheck').onclick = () => $$('#exportTaskList input[type="checkbox"]').forEach((c) => { c.checked = true; });
  $('#btnExportNoneCheck').onclick = () => $$('#exportTaskList input[type="checkbox"]').forEach((c) => { c.checked = false; });
  $('#btnConfirmExport').onclick = confirmExportModal;
  $('#importFile').onchange = importTasks;
  $('#btnSaveTask').onclick = () => saveTask();
  $('#btnDeleteTask').onclick = deleteEditingTask;
  $('#btnSaveSettings').onclick = saveSettings;
  $('#btnSaveSecret').onclick = saveSecret;

  document.addEventListener('click', (event) => {
    if (!event.target.closest('.task')) {
      $$('.menu').forEach((menu) => menu.remove());
    }
    if (!event.target.closest('.step-insert')) closeInsertMenus();
    const insertPick = event.target.closest('[data-insert-type]');
    if (insertPick) {
      insertStepAt(insertPick.dataset.insertType, insertPick.dataset.at);
    }
    const closer = event.target.closest('[data-close]');
    if (closer) requestClose(closer.dataset.close);
    const opener = event.target.closest('[data-open]');
    if (opener) openFolder(opener.dataset.open);
    if (event.target.classList.contains('modal') && BACKDROP_CLOSE.has(event.target.id)) {
      requestClose(event.target.id);
    }
  });

  $('#exampleBar').addEventListener('click', async (event) => {
    const button = event.target.closest('[data-template]');
    if (!button) return;
    button.disabled = true;
    try {
      const res = await api(`/api/templates/${button.dataset.template}`, { method: 'POST' });
      if (res.ok && res.task) {
        await refresh(true);
        openEditor(res.task);
        toast('예시를 만들었습니다. [🎯 위치 찍기]만 눌러 주세요.', 'ok');
      } else {
        toast(res.message || '예시를 만들지 못했습니다.', 'err');
      }
    } catch (err) { toast(err.message, 'err'); }
    finally { button.disabled = false; }
  });

  $('#taskList').addEventListener('click', onTaskClick);
  $('#taskList').addEventListener('change', onTaskToggle);
  $$('.palette-btn[data-add]').forEach((button) => {
    button.onclick = () => {
      if (!S.editor) return;
      S.editor.steps.push(newStep(button.dataset.add));
      markDirty();
      renderSteps();
      const cards = $$('.step');
      const last = cards[cards.length - 1];
      if (last) last.scrollIntoView({ behavior: 'smooth', block: 'center' });
    };
  });
  $('#stepList').addEventListener('click', onStepClick);
  $('#stepRunList').addEventListener('click', onStepRunListClick);
  $('#stepList').addEventListener('input', onStepInput);
  $('#stepList').addEventListener('change', onStepInput);
  $('#stepList').addEventListener('dragstart', onStepDragStart);
  $('#stepList').addEventListener('dragover', onStepDragOver);
  $('#stepList').addEventListener('drop', onStepDrop);
  $('#stepList').addEventListener('dragend', onStepDragEnd);
  $('#scheduleTypes').addEventListener('click', onScheduleType);
  $('#scheduleDetail').addEventListener('input', onScheduleDetail);
  $('#scheduleDetail').addEventListener('click', onScheduleDetailClick);
  $('#fName').addEventListener('input', () => { if (S.editor) { S.editor.name = $('#fName').value; markDirty(); } });
  $('#fNote').addEventListener('input', () => { if (S.editor) { S.editor.note = $('#fNote').value; markDirty(); } });
  $('#fTimeout').addEventListener('input', () => {
    if (S.editor) { S.editor.timeoutSeconds = Math.max(60, Math.round((Number($('#fTimeout').value) || 10) * 60)); markDirty(); }
  });
  $('#sAutostart').addEventListener('change', () => {});
  $('#sMinimize').addEventListener('change', () => {});
}

/* ------------------------------------------------------------ refresh */
async function refresh(full = false) {
  if (S.polling) return;
  S.polling = true;
  try {
    const data = await api('/api/state');
    if (data.ok) {
      S.data = data;
      S.recorder = data.recorder || null;
      renderStatus();
      renderTasks();
      renderRuns();
      renderPause();
      renderRunCard();
      syncRecorder(data.recorder);
      if (full) {
        $('#dataDir').textContent = data.dataDir || '-';
        $('#version').textContent = data.version || version;
      }
      if ($('#settingsModal').classList.contains('hidden') === false) {
        renderSecrets();
      }
    }
  } catch (err) {
    if (err.message !== 'unauthorized') console.warn(err);
  } finally {
    S.polling = false;
  }
}

function renderStatus() {
  const pill = $('#statusPill');
  const text = $('#statusText');
  const engine = S.data?.engine || {};
  pill.classList.remove('busy', 'paused');
  if (engine.pause?.active) {
    pill.classList.add('paused');
    text.textContent = '잠깐 멈춤';
  } else if (engine.current) {
    pill.classList.add('busy');
    text.textContent = '실행 중';
  } else {
    text.textContent = '준비됨';
  }
}

function renderPause() {
  const pause = S.data?.engine?.pause;
  const bar = $('#pauseBar');
  if (pause?.active) {
    bar.classList.remove('hidden');
    let message = pause.message || '직접 할 일을 마친 뒤 [계속하기]를 눌러 주세요.';
    if (pause.remainingSec) message += ` (${minutesText(pause.remainingSec)} 남음)`;
    $('#pauseMessage').textContent = message;
  } else {
    bar.classList.add('hidden');
  }
}

function renderRunCard() {
  const current = S.data?.engine?.current;
  const card = $('#runCard');
  if (!current) { card.classList.add('hidden'); return; }
  card.classList.remove('hidden');
  $('#runTitle').textContent = `'${current.name}' 실행 중`;
  const scope = $('#runScope');
  if (scope) {
    const scopeLabel = current.scopeText || '';
    scope.textContent = scopeLabel ? `▶ ${scopeLabel} 실행 중` : '';
    scope.classList.toggle('hidden', !scopeLabel);
  }
  const stepInfo = current.stepIndex && current.total ? ` · ${current.stepIndex}/${current.total}단계` : '';
  $('#runProgress').textContent = (current.progress || '준비 중…') + stepInfo;
  const logs = (S.data?.engine?.currentLogs || []).slice(-8).map((row) => `${row.t}  ${row.m}`).join('\n');
  const logBox = $('#runLog');
  logBox.textContent = logs;
  logBox.scrollTop = logBox.scrollHeight;
}

function renderTasks() {
  const tasks = S.data?.tasks || [];
  const list = $('#taskList');
  $('#emptyTasks').classList.toggle('hidden', tasks.length > 0);
  $('#taskSummary').textContent = tasks.length
    ? `${tasks.length}개 작업 · 예약된 작업은 트레이에서 계속 실행됩니다.`
    : '아직 만든 작업이 없습니다.';
  list.innerHTML = tasks.map((task, index) => {
    const steps = (task.steps || []).filter((step) => step.enabled !== false);
    const mini = steps.slice(0, 4).map((step) => `<span class="mini-step">${META[step.type]?.icon || '•'} ${esc(META[step.type]?.label || step.type)}</span>`).join('');
    const more = steps.length > 4 ? `<span class="mini-step">+${steps.length - 4}</span>` : '';
    const last = task.lastRun
      ? `${statusIcon(task.lastRun.status)} ${lastText(task.lastRun)} · ${timeAgo(task.lastRun.at)}`
      : '아직 실행한 적이 없습니다';
    const note = task.note ? `<p class="task-note">${esc(task.note)}</p>` : '';
    return `
      <article class="task ${task.enabled ? '' : 'off'} ${task.running ? 'running' : ''}" data-id="${esc(task.id)}">
        <div class="task-top">
          <div class="task-icon">${steps[0] ? (META[steps[0].type]?.icon || '🤖') : '🤖'}</div>
          <div class="task-title">
            <h3 title="${esc(task.name)}">${esc(task.name)}</h3>
            <p class="task-schedule">${esc(task.scheduleText)}${task.nextRunText && task.nextRunText !== '-' ? ` · <b>다음 ${esc(task.nextRunText)}</b>` : ''}</p>
          </div>
          <label class="switch" title="켜기/끄기">
            <input type="checkbox" data-act="toggle" ${task.enabled ? 'checked' : ''}>
            <span></span>
          </label>
        </div>
        ${note}
        <div class="task-steps">${mini}${more}<button class="mini-step step-pick" data-act="pick-step" title="원하는 단계부터, 또는 한 단계만 실행">▶ 단계 골라 실행</button></div>
        <div class="task-actions">
          <button class="btn primary run" data-act="run">▶ 지금 실행</button>
          <button class="btn ghost" data-act="edit">편집</button>
          <button class="btn ghost" data-act="menu">⋯</button>
        </div>
        <div class="task-last">${last}</div>
        <div class="menu hidden">
          <button data-act="pick-step">▶ 단계 골라 실행 (일부만)</button>
          <button data-act="export-one">📤 이 작업만 내보내기</button>
          <button data-act="duplicate">📋 복사하기</button>
          <button data-act="move-up" ${index === 0 ? 'disabled' : ''}>↑ 위로</button>
          <button data-act="move-down" ${index === tasks.length - 1 ? 'disabled' : ''}>↓ 아래로</button>
          <button class="danger" data-act="del">🗑 삭제</button>
        </div>
      </article>`;
  }).join('');
}

function lastText(run) {
  if (run.status === 'success') return '성공';
  if (run.status === 'error') return '실패';
  if (run.status === 'stopped') return '중지됨';
  return run.status || '';
}

function renderRuns() {
  const runs = (S.data?.runs || []).slice(0, 12);
  const box = $('#runs');
  if (!runs.length) {
    box.innerHTML = '<div class="run-empty">아직 실행 기록이 없습니다. [▶ 지금 실행]을 눌러 보세요.</div>';
    return;
  }
  box.innerHTML = runs.map((run) => {
    const icon = run.status === 'success' ? '✅' : run.status === 'error' ? '❌' : '⏹';
    const scopeTag = run.scopeText ? ` <em class="run-scope-tag">${esc(run.scopeText)}</em>` : '';
    return `<div class="run-row" title="${esc(run.message || '')}">
      <span class="run-status">${icon}</span>
      <span class="run-name">${esc(run.name || '작업')}${scopeTag}</span>
      <span class="run-msg">${esc(run.message || '')}</span>
      <span class="run-meta">${esc(run.durationText || `${run.durationSec || 0}초`)} · ${timeAgo(run.ts)}</span>
    </div>`;
  }).join('');
}

/* ------------------------------------------------------------ task actions */
async function onTaskClick(event) {
  const button = event.target.closest('[data-act]');
  if (!button) return;
  const card = button.closest('.task');
  const task = (S.data?.tasks || []).find((item) => item.id === card?.dataset.id);
  if (!task) return;
  const act = button.dataset.act;

  if (act === 'menu') {
    const menu = card.querySelector('.menu');
    const wasHidden = menu.classList.contains('hidden');
    $$('.menu').forEach((item) => item.classList.add('hidden'));
    menu.classList.toggle('hidden', !wasHidden);
    event.stopPropagation();
    return;
  }
  if (act === 'run') {
    button.disabled = true;
    try {
      const res = await api(`/api/tasks/${task.id}/run`, { method: 'POST' });
      toast(res.ok ? '실행을 시작했습니다.' : (res.message || '실행할 수 없습니다.'), res.ok ? 'ok' : 'err');
      await refresh(true);
    } catch (err) { toast(err.message, 'err'); }
    finally { button.disabled = false; }
    return;
  }
  if (act === 'edit') { openEditor(task); return; }
  if (act === 'pick-step') {
    card.querySelector('.menu')?.classList.add('hidden');
    openStepRun(task);
    return;
  }
  if (act === 'duplicate') {
    try {
      await api(`/api/tasks/${task.id}/duplicate`, { method: 'POST' });
      toast('작업을 복사했습니다.', 'ok');
      await refresh(true);
    } catch (err) { toast(err.message, 'err'); }
    return;
  }
  if (act === 'move-up' || act === 'move-down') {
    try {
      await api(`/api/tasks/${task.id}/move`, { method: 'POST', body: { delta: act === 'move-up' ? -1 : 1 } });
      await refresh(true);
    } catch (err) { toast(err.message, 'err'); }
    return;
  }
  if (act === 'del') {
    if (!confirm(`'${task.name}' 작업을 삭제할까요?\n삭제하면 되돌릴 수 없습니다.`)) return;
    try {
      await api(`/api/tasks/${task.id}`, { method: 'DELETE' });
      toast('작업을 삭제했습니다.', 'ok');
      await refresh(true);
    } catch (err) { toast(err.message, 'err'); }
    return;
  }
  if (act === 'export-one') {
    card.querySelector('.menu')?.classList.add('hidden');
    await exportTasks([task.id], task.name);
  }
}

async function onTaskToggle(event) {
  const input = event.target.closest('[data-act="toggle"]');
  if (!input) return;
  const card = input.closest('.task');
  try {
    await api(`/api/tasks/${card.dataset.id}/toggle`, { method: 'POST' });
    await refresh(true);
  } catch (err) {
    toast(err.message, 'err');
    input.checked = !input.checked;
  }
}

async function stopRun() {
  try {
    const res = await api('/api/stop', { method: 'POST' });
    toast(res.message || '중지했습니다.', res.ok ? 'ok' : '');
    await refresh(true);
  } catch (err) { toast(err.message, 'err'); }
}

async function continueRun() {
  try {
    const res = await api('/api/pause/continue', { method: 'POST' });
    if (!res.ok) toast(res.message || '지금은 멈춰 있지 않습니다.', 'err');
    await refresh(true);
  } catch (err) { toast(err.message, 'err'); }
}

/* ------------------------------------------------------------ 단계 골라 실행 */
function stepRunRow(step, index) {
  const meta = META[step.type] || { icon: '•', label: step.type };
  const off = step.enabled === false;
  const label = step.description || meta.label;
  return `<div class="step-run-row ${off ? 'off' : ''}">
    <span class="step-num">${index + 1}</span>
    <span class="step-icon">${meta.icon}</span>
    <div class="step-run-copy">
      <b>${esc(label)}</b>
      <small>${esc(stepSummary(step))}${off ? ' · 꺼짐(⏸)' : ''}</small>
    </div>
    <button class="btn tiny primary" data-run-from="${index + 1}" ${off ? 'disabled' : ''} title="이 단계부터 마지막 단계까지 실행">▶ 여기서부터 실행</button>
    <button class="btn tiny ghost" data-run-only="${index + 1}" ${off ? 'disabled' : ''} title="이 단계 하나만 실행">⚡ 이 단계만 실행</button>
  </div>`;
}

function openStepRun(task) {
  if (!task) return;
  S.stepRunTaskId = task.id;
  const steps = task.steps || [];
  $('#stepRunTitle').textContent = `'${task.name}' — 어느 단계부터 실행할까요?`;
  $('#stepRunList').innerHTML = steps.length
    ? steps.map(stepRunRow).join('')
    : '<p class="hint">이 작업에는 아직 단계가 없습니다. [편집]에서 단계를 먼저 추가해 주세요.</p>';
  openModal('stepRunModal');
}

function onStepRunListClick(event) {
  const from = event.target.closest('[data-run-from]');
  const only = event.target.closest('[data-run-only]');
  const button = from || only;
  if (!button || button.disabled) return;
  const number = Number(from ? from.dataset.runFrom : only.dataset.runOnly) || 0;
  if (!number) return;
  runScope(S.stepRunTaskId, number, Boolean(only));
}

async function runScope(taskId, startStep, single) {
  if (!taskId) return false;
  const body = single ? { single_step: startStep } : { start_step: startStep };
  try {
    const res = await api(`/api/tasks/${taskId}/run`, { method: 'POST', body });
    if (!res.ok) { toast(res.message || '실행할 수 없습니다.', 'err'); return false; }
    const modal = $('#stepRunModal');
    if (modal && !modal.classList.contains('hidden')) closeModal('stepRunModal');
    toast(res.message || (single
      ? `${startStep}번 단계 하나만 실행을 시작했습니다.`
      : `${startStep}번 단계부터 실행을 시작했습니다.`), 'ok');
    await refresh(true);
    return true;
  } catch (err) { toast(err.message, 'err'); return false; }
}

/* 편집 창의 단계 카드에서 바로 실행 — 저장하지 않은 수정이 있으면 먼저 저장한다. */
async function runFromEditor(index, single) {
  const step = S.editor?.steps[index];
  const taskId = S.editingId;
  if (!step) return;
  const number = index + 1;
  if (!taskId) {
    toast('먼저 [저장]을 누르면 이 단계부터 실행할 수 있습니다.', 'err');
    return;
  }
  if (step.enabled === false) {
    toast('꺼진 단계입니다. 단계를 켜고 다시 눌러 주세요.', 'err');
    return;
  }
  const where = single ? `${number}번 단계 하나만` : `${number}번 단계부터`;
  if (S.editorDirty) {
    if (!confirm(`저장하지 않은 수정 사항이 있습니다.\n저장하고 ${where} 실행할까요?`)) return;
    const saved = await saveTask({ quiet: true });
    if (!saved) return;
  } else {
    closeModal('editorModal');
  }
  await runScope(taskId, number, single);
}

/* ------------------------------------------------------------ editor */
function openEditor(task) {
  S.editingId = task?.id || null;
  S.editor = task ? {
    name: task.name || '',
    note: task.note || '',
    steps: clone(task.steps || []),
    schedule: clone(task.schedule || { type: 'manual', time: '09:00' }),
    timeoutSeconds: task.timeoutSeconds || 600,
    enabled: task.enabled !== false,
  } : {
    name: '',
    note: '',
    steps: [],
    schedule: { type: 'manual', time: '09:00', days: [0, 1, 2, 3, 4], day: 1 },
    timeoutSeconds: 600,
    enabled: true,
  };
  if (!S.editor.schedule.days) S.editor.schedule.days = [0, 1, 2, 3, 4];
  if (!S.editor.schedule.day) S.editor.schedule.day = 1;
  S.editorDirty = false;
  S.editor.steps.forEach((step) => {
    if (!META[step.type]) step.type = 'wait';
    if (step.type === 'screen_click') { step.x = Number(step.x) || 0; step.y = Number(step.y) || 0; }
  });

  $('#editorKicker').textContent = task ? '작업 편집' : '새 작업';
  $('#editorTitle').textContent = task ? '이 작업을 고쳐요' : '무엇을 자동으로 할까요?';
  $('#fName').value = S.editor.name;
  $('#fNote').value = S.editor.note;
  $('#fTimeout').value = Math.max(1, Math.round((S.editor.timeoutSeconds || 600) / 60));
  $('#btnDeleteTask').classList.toggle('hidden', !task);
  renderSteps();
  renderSchedule();
  openModal('editorModal');
  loadWindows(false);
  loadProfiles(false);
  setTimeout(() => $('#fName').focus(), 80);
}

/*: 단계 사이에 끼울 수 있는 블록 — 순서대로 보여 준다. */
const INSERT_TYPES = [
  ['open_url', '🌐', '주소 열기'],
  ['focus_window', '🪟', '창 앞으로'],
  ['screen_click', '🖱️', '화면 클릭'],
  ['mouse_scroll', '📜', '마우스 스크롤'],
  ['type_text', '⌨️', '글자 입력'],
  ['key_press', '⏎', '키 입력'],
  ['wait', '⏳', '기다리기'],
  ['pause', '⏸', '직접 조작 기다리기'],
  ['launch_app', '🖥', '프로그램 실행'],
];

function renderSteps() {
  const steps = S.editor?.steps || [];
  const list = $('#stepList');
  $('#emptySteps').classList.toggle('hidden', steps.length > 0);
  if (!steps.length) {
    list.innerHTML = '';
    return;
  }
  const parts = [insertRow(0)];
  steps.forEach((step, index) => {
    parts.push(stepCard(step, index));
    parts.push(insertRow(index + 1));
  });
  list.innerHTML = parts.join('');
}

function insertRow(index) {
  const total = S.editor?.steps.length || 0;
  let label = '＋ 여기에 단계 추가';
  if (total === 0 || index === 0) label = '＋ 맨 위에 단계 추가';
  else if (index >= total) label = '＋ 맨 끝에 단계 추가';
  return `<div class="step-insert" data-insert="${index}">
    <button class="insert-btn" data-act="insert-open" data-at="${index}" title="이 자리에 새 단계를 넣습니다">${label}</button>
  </div>`;
}

function closeInsertMenus() {
  $$('.insert-menu').forEach((menu) => menu.remove());
  $$('.step-insert.open').forEach((row) => row.classList.remove('open'));
}

function openInsertMenu(button) {
  const row = button.closest('.step-insert');
  if (!row) return;
  const at = Number(button.dataset.at) || 0;
  const alreadyOpen = row.classList.contains('open');
  closeInsertMenus();
  if (alreadyOpen) return;
  row.classList.add('open');
  const menu = document.createElement('div');
  menu.className = 'insert-menu';
  menu.innerHTML = INSERT_TYPES
    .map(([type, icon, label]) => `<button data-insert-type="${type}" data-at="${at}"><span>${icon}</span>${label}</button>`)
    .join('');
  row.appendChild(menu);
  const item = menu.querySelector('button');
  if (item) item.focus();
}

function insertStepAt(type, at) {
  if (!S.editor) return;
  const index = Math.max(0, Math.min(S.editor.steps.length, Number(at) || 0));
  S.editor.steps.splice(index, 0, newStep(type));
  markDirty();
  closeInsertMenus();
  renderSteps();
  const card = $(`.step[data-i="${index}"]`);
  if (card) {
    card.scrollIntoView({ behavior: 'smooth', block: 'center' });
    card.classList.add('flash');
    setTimeout(() => card.classList.remove('flash'), 900);
  }
}

/* ------------------------------------------------------------ 드래그 순서 변경 */
let dragIndex = null;
let dropIndex = null;

function resetDragState() {
  dragIndex = null;
  dropIndex = null;
  $$('.step').forEach((card) => card.classList.remove('dragging', 'drop-before', 'drop-after'));
}

function insertPointFor(clientY) {
  const cards = $$('.step', $('#stepList'));
  for (let i = 0; i < cards.length; i += 1) {
    const rect = cards[i].getBoundingClientRect();
    if (clientY < rect.top + rect.height / 2) return i;
  }
  return cards.length;
}

function onStepDragStart(event) {
  const card = event.target.closest('.step');
  if (!card) return;
  // 입력칸·버튼 위에서 시작한 드래그(글자 선택, 클릭)는 순서 변경으로 보지 않는다.
  if (event.target.closest('input, select, textarea, button, a, label')) {
    event.preventDefault();
    return;
  }
  dragIndex = Number(card.dataset.i);
  dropIndex = null;
  closeInsertMenus();
  card.classList.add('dragging');
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = 'move';
    try { event.dataTransfer.setData('text/plain', String(dragIndex)); } catch (_e) { /* 일부 브라우저 */ }
  }
}

function onStepDragOver(event) {
  if (dragIndex === null) return;
  const list = $('#stepList');
  if (!list || !list.querySelector('.step')) return;
  event.preventDefault();
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
  const at = insertPointFor(event.clientY);
  if (at === dropIndex) return;
  dropIndex = at;
  const cards = $$('.step', list);
  cards.forEach((card) => card.classList.remove('drop-before', 'drop-after'));
  if (!cards.length) return;
  if (at < cards.length) cards[at].classList.add('drop-before');
  else cards[cards.length - 1].classList.add('drop-after');
}

function onStepDrop(event) {
  if (dragIndex === null) return;
  event.preventDefault();
  const from = dragIndex;
  const at = dropIndex === null ? insertPointFor(event.clientY) : dropIndex;
  resetDragState();
  if (!S.editor || at === from || at === from + 1) return;
  const [item] = S.editor.steps.splice(from, 1);
  const target = at > from ? at - 1 : at;
  S.editor.steps.splice(target, 0, item);
  markDirty();
  renderSteps();
  toast(`순서를 바꿨습니다 (${from + 1}번 → ${target + 1}번)`, 'ok');
}

function onStepDragEnd() {
  resetDragState();
}

function stepCard(step, index) {
  const meta = META[step.type] || { icon: '•', label: step.type };
  let body = '';
  if (step.type === 'open_url') {
    body = `<input class="wide" data-prop="url" type="text" value="${esc(step.url || '')}" placeholder="https://business.kakao.com">
      <label class="small">어디서 열기</label>
      <div class="row">
        <select class="wide" data-prop="browserValue">${browserOptions(step)}</select>
        <button class="chip" data-act="profiles" title="크롬·엣지 프로필을 다시 읽습니다">🔄 프로필 새로 고침</button>
      </div>
      <p class="hint">${browserHint(step)}</p>`;
  } else if (step.type === 'focus_window') {
    const windows = S.windows || [];
    body = `<div class="row">
        <select class="wide" data-prop="windowPick" title="지금 열려 있는 창 전체">
          <option value="">— 열려 있는 창에서 고르기 (${windows.length}개) —</option>
          ${windows.map((item) => `<option value="${esc(item.title)}" ${item.title === step.window ? 'selected' : ''}>${esc(item.title)}${item.process ? ` — ${esc(item.process)}` : ''}</option>`).join('')}
        </select>
        <button class="chip" data-act="windows" title="창 목록을 다시 읽습니다">🔄 창 목록</button>
      </div>
      <input class="wide" data-prop="window" type="text" value="${esc(step.window || '')}" placeholder="창 제목 일부 (예: Chrome, 카카오, 국민은행)">
      <label class="small"><input type="checkbox" data-prop="maximize" ${step.maximize !== false ? 'checked' : ''}> 최대화하기</label>
      <p class="hint">${windows.length
        ? `위 목록에는 지금 열려 있는 창 ${windows.length}개가 입력칸 글자와 상관없이 모두 나옵니다. 직접 제목 일부를 적어도 됩니다.`
        : '아직 읽은 창 목록이 없습니다. [🔄 창 목록]을 눌러 주세요.'}</p>`;
  } else if (step.type === 'screen_click') {
    const missing = (Number(step.x) || 0) === 0 && (Number(step.y) || 0) === 0;
    body = `<div class="row">
        <label class="small">X <input class="coord" data-prop="x" type="number" value="${Number(step.x) || 0}"></label>
        <label class="small">Y <input class="coord" data-prop="y" type="number" value="${Number(step.y) || 0}"></label>
        <select data-prop="button">
          <option value="left" ${step.button === 'left' || !step.button ? 'selected' : ''}>왼쪽 클릭</option>
          <option value="double" ${step.button === 'double' ? 'selected' : ''}>더블클릭</option>
          <option value="right" ${step.button === 'right' ? 'selected' : ''}>오른쪽 클릭</option>
        </select>
        ${pickDelaySelect()}
        <button class="pick-btn" data-act="pick">🎯 위치 찍기</button>
      </div>
      ${missing ? '<span class="warn-badge">아직 위치를 찍지 않았습니다 — [🎯 위치 찍기]를 눌러 주세요</span>' : `<span class="coord-badge">저장된 위치 (${Number(step.x)}, ${Number(step.y)})</span>`}
      <div class="thumb">${step.thumb ? `<img src="${esc(step.thumb)}" alt="클릭 위치 미리보기">` : '<span class="thumb-empty">위치를 찍으면 이 근처 화면이 작게 보여요.</span>'}<span class="thumb-empty">버튼을 누른 뒤 선택한 시간 안에 마우스를 클릭할 곳에 올려 두세요.</span></div>`;
  } else if (step.type === 'mouse_scroll') {
    const clicks = step.clicks !== undefined && step.clicks !== null
      ? Number(step.clicks)
      : (step.delta ? Math.round(Number(step.delta) / 120) : -3);
    const absClicks = Math.max(1, Math.abs(clicks || -3));
    const dir = clicks < 0 ? 'down' : 'up';
    const hasPos = step.x !== null && step.x !== undefined && step.x !== '' && (Number(step.x) !== 0 || Number(step.y) !== 0);
    body = `<div class="row">
        <label class="small">방향
          <select data-prop="scroll_dir">
            <option value="down" ${dir === 'down' ? 'selected' : ''}>아래로 스크롤 (▼)</option>
            <option value="up" ${dir === 'up' ? 'selected' : ''}>위로 스크롤 (▲)</option>
          </select>
        </label>
        <label class="small">칸 수 (휠 회전)
          <input class="coord" data-prop="scroll_amount" type="number" min="1" max="100" value="${absClicks}"> 칸
        </label>
      </div>
      <div class="row">
        <label class="small">X <input class="coord" data-prop="x" type="number" value="${step.x !== null && step.x !== undefined ? Number(step.x) : ''}" placeholder="마우스 위치"></label>
        <label class="small">Y <input class="coord" data-prop="y" type="number" value="${step.y !== null && step.y !== undefined ? Number(step.y) : ''}" placeholder="마우스 위치"></label>
        ${pickDelaySelect()}
        <button class="pick-btn" data-act="pick">🎯 위치 찍기</button>
      </div>
      <p class="hint">X, Y를 비워두면 현재 마우스 커서가 있는 위치에서 휠을 굴립니다.</p>`;
  } else if (step.type === 'type_text') {
    const secrets = S.data?.secrets || [];
    const secretMode = Boolean(step.secretRef) || step._secretMode;
    body = `<div class="seg small">
        <button data-act="mode-text" class="${secretMode ? '' : 'active'}">글자 직접 입력</button>
        <button data-act="mode-secret" class="${secretMode ? 'active' : ''}">비밀번호 보관함</button>
      </div>
      ${secretMode
        ? `<div class="row"><select class="wide" data-prop="secretRef">
             <option value="">— 등록한 비밀번호 선택 —</option>
             ${secrets.map((item) => `<option value="${esc(item.name)}" ${step.secretRef === item.name ? 'selected' : ''}>${esc(item.name)}</option>`).join('')}
           </select></div>
           <p class="hint">${secrets.length ? '값은 화면·기록·내보내기에 나오지 않습니다.' : '등록된 비밀번호가 없습니다. [⚙️ 설정] → 비밀번호 보관함에서 먼저 등록해 주세요.'}</p>`
        : `<textarea data-prop="text" placeholder="입력할 글자 (한글 OK)">${esc(step.text || '')}</textarea>`}
      <label class="small">입력 방법
        <select data-prop="method">
          <option value="paste" ${step.method !== 'type' ? 'selected' : ''}>붙여넣기 (빠르고 한글 안전)</option>
          <option value="type" ${step.method === 'type' ? 'selected' : ''}>한 글자씩 입력 (붙여넣기가 막힌 곳)</option>
        </select>
      </label>`;
  } else if (step.type === 'key_press') {
    body = `<div class="row"><input data-prop="keys" type="text" value="${esc(step.keys || 'Enter')}" placeholder="Enter"></div>
      <div class="chips">
        ${['Enter', 'Tab', 'Esc', 'Ctrl+S', 'Ctrl+L', 'F5'].map((key) => `<button class="chip" data-act="key" data-key="${key}">${key}</button>`).join('')}
      </div>`;
  } else if (step.type === 'wait') {
    body = `<div class="row">
        <div class="chips">
          ${[3, 5, 10, 30].map((sec) => `<button class="chip" data-act="wait" data-sec="${sec}">${sec}초</button>`).join('')}
        </div>
        <label class="small"><input class="coord" data-prop="seconds" type="number" min="0" step="1" value="${Number(step.ms || 0) / 1000}"> 초</label>
      </div>`;
  } else if (step.type === 'pause') {
    body = `<textarea data-prop="message" placeholder="예: 공동인증서 로그인을 직접 마친 뒤 [계속하기]를 누르세요.">${esc(step.message || '')}</textarea>
      <label class="small">최대 기다림 <input class="coord" data-prop="timeoutMin" type="number" min="1" value="${Math.max(1, Math.round((Number(step.timeoutSec) || 600) / 60))}"> 분</label>
      <p class="hint">실행 중 화면 위에 노란 배너가 뜹니다. 직접 일을 마치고 [계속하기]를 누르면 이어서 진행합니다.</p>`;
  } else if (step.type === 'launch_app') {
    body = `<div class="row">
        <input class="wide" data-prop="path" type="text" value="${esc(step.path || '')}" placeholder="C:\\Program Files\\...\\프로그램.exe">
        <button class="chip" data-act="pick-file">📂 찾아보기</button>
      </div>
      <label class="small"><input type="checkbox" data-prop="wait" ${step.wait ? 'checked' : ''}> 프로그램이 끝날 때까지 기다리기</label>`;
  } else if (step.type === 'download_url') {
    body = `<input class="wide" data-prop="url" type="text" value="${esc(step.url || '')}" placeholder="https://.../파일.xlsx">
      <input class="wide" data-prop="filename" type="text" value="${esc(step.filename || '')}" placeholder="저장할 파일 이름 (비우면 자동)">`;
  }
  return `<div class="step ${step.enabled === false ? 'off' : ''}" data-i="${index}">
    <div class="step-head" draggable="true" title="왼쪽 ⠿ 를 잡고 끌어서 순서를 바꿀 수 있어요">
      <span class="drag-handle" aria-hidden="true">⠿</span>
      <span class="step-num">${index + 1}</span>
      <span class="step-icon">${meta.icon}</span>
      <b>${meta.label}</b>
      <span class="spacer"></span>
      <button class="mini" data-act="up" title="위로" ${index === 0 ? 'disabled' : ''}>↑</button>
      <button class="mini" data-act="down" title="아래로" ${index === (S.editor.steps.length - 1) ? 'disabled' : ''}>↓</button>
      <button class="mini" data-act="step-toggle" title="${step.enabled === false ? '켜기' : '끄기'}">${step.enabled === false ? '▶' : '⏸'}</button>
      <button class="mini danger" data-act="del-step" title="이 단계 삭제">🗑</button>
    </div>
    <div class="step-body">
      ${body}
      <input class="desc" data-prop="description" type="text" value="${esc(step.description || '')}" placeholder="이 단계 설명 (선택 — 비워 두면 자동)">
      <div class="step-run-bar">
        <span class="step-run-hint">${!S.editingId
          ? '저장하면 이 단계부터 / 하나만 실행할 수 있어요'
          : (step.enabled === false ? '꺼진 단계입니다 (⏸)' : '이 단계만 따로:')}</span>
        <span class="spacer"></span>
        <button class="chip run-from" data-act="run-from" ${!S.editingId || step.enabled === false ? 'disabled' : ''} title="이 단계부터 마지막 단계까지 실행합니다">▶ 여기서부터 실행</button>
        <button class="chip run-only" data-act="run-only" ${!S.editingId || step.enabled === false ? 'disabled' : ''} title="이 단계 하나만 실행합니다">⚡ 이 단계만 실행</button>
      </div>
    </div>
  </div>`;
}

function onStepClick(event) {
  const button = event.target.closest('[data-act]');
  if (!button) return;
  // 단계 사이에 넣기 버튼은 카드 밖(삽입 줄)에 있다.
  if (button.dataset.act === 'insert-open') {
    openInsertMenu(button);
    return;
  }
  const card = button.closest('.step');
  if (!card) return;
  const index = Number(card.dataset.i);
  const step = S.editor?.steps[index];
  if (!step) return;
  const act = button.dataset.act;

  if (act === 'run-from' || act === 'run-only') {
    runFromEditor(index, act === 'run-only');
    return;
  }
  if (act === 'up' || act === 'down') {
    const target = act === 'up' ? index - 1 : index + 1;
    if (target < 0 || target >= S.editor.steps.length) return;
    const [item] = S.editor.steps.splice(index, 1);
    S.editor.steps.splice(target, 0, item);
    markDirty();
    renderSteps();
    return;
  }
  if (act === 'del-step') {
    S.editor.steps.splice(index, 1);
    markDirty();
    renderSteps();
    return;
  }
  if (act === 'step-toggle') {
    step.enabled = step.enabled === false;
    markDirty();
    renderSteps();
    return;
  }
  if (act === 'pick') {
    startPick(index, button);
    return;
  }
  if (act === 'mode-text') {
    step.secretRef = '';
    step._secretMode = false;
    markDirty();
    renderSteps();
    return;
  }
  if (act === 'mode-secret') {
    step._secretMode = true;
    if (!step.secretRef) {
      const first = (S.data?.secrets || [])[0];
      step.secretRef = first ? first.name : '';
    }
    markDirty();
    renderSteps();
    return;
  }
  if (act === 'key') {
    step.keys = button.dataset.key;
    markDirty();
    renderSteps();
    return;
  }
  if (act === 'wait') {
    step.ms = Number(button.dataset.sec) * 1000;
    markDirty();
    renderSteps();
    return;
  }
  if (act === 'windows') {
    loadWindows(true);
    return;
  }
  if (act === 'profiles') {
    loadProfiles(true);
    return;
  }
  if (act === 'pick-file') {
    pickFile(button, index);
  }
}

function onStepInput(event) {
  const input = event.target;
  const card = input.closest('.step');
  if (!card) return;
  const step = S.editor?.steps[Number(card.dataset.i)];
  if (!step) return;
  if (input.hasAttribute('data-pick-delay')) {
    S.pickDelay = Number(input.value) || 3;
    return;
  }
  const prop = input.dataset.prop;
  if (!prop) return;
  markDirty();
  if (input.type === 'checkbox') {
    step[prop] = input.checked;
    return;
  }
  if (prop === 'seconds') {
    step.ms = Math.max(0, Math.round((Number(input.value) || 0) * 1000));
    return;
  }
  if (prop === 'timeoutMin') {
    step.timeoutSec = Math.max(10, Math.round((Number(input.value) || 1) * 60));
    return;
  }
  if (prop === 'windowPick') {
    const title = String(input.value || '');
    if (title) {
      step.window = title;
      renderSteps();
    }
    return;
  }
  if (prop === 'browserValue') {
    const value = String(input.value || 'auto');
    if (value === 'auto') {
      step.browser = 'auto';
      step.profile = '';
      step.profileName = '';
    } else {
      const cut = value.indexOf('|');
      step.browser = cut === -1 ? value : value.slice(0, cut);
      step.profile = cut === -1 ? '' : value.slice(cut + 1);
      const match = (S.profiles || []).find(
        (item) => item.browser === step.browser && item.dir === step.profile
      );
      step.profileName = match ? match.label : step.profile;
    }
    renderSteps();
    return;
  }
  if (prop === 'scroll_dir' || prop === 'scroll_amount') {
    const card = input.closest('.step');
    const dir = card.querySelector('[data-prop="scroll_dir"]')?.value || 'down';
    const amt = Math.max(1, Math.min(100, Math.round(Number(card.querySelector('[data-prop="scroll_amount"]')?.value) || 3)));
    step.clicks = dir === 'down' ? -amt : amt;
    step.delta = step.clicks * 120;
    if (event.type === 'change') renderSteps();
    return;
  }
  if (prop === 'x' || prop === 'y') {
    if (step.type === 'mouse_scroll' && input.value.trim() === '') {
      step[prop] = null;
    } else {
      step[prop] = Math.max(0, Math.round(Number(input.value) || 0));
    }
    if (event.type === 'change') renderSteps();
    return;
  }
  step[prop] = input.value;
}

async function startPick(index, button) {
  if (S.picking) return;
  S.picking = true;
  button.classList.add('counting');
  let count = S.pickDelay;
  button.textContent = `${count}초 뒤 찍기…`;
  const timer = setInterval(() => {
    count -= 1;
    if (count > 0) button.textContent = `${count}초 뒤 찍기…`;
    else button.textContent = '위치 읽는 중…';
  }, 1000);
  try {
    await sleep(S.pickDelay * 1000);
    const res = await api('/api/pointer?thumb=1');
    if (!res.ok) {
      toast(res.message || '마우스 위치를 읽지 못했습니다.', 'err');
      return;
    }
    if (!S.editor?.steps[index]) return;
    const step = S.editor.steps[index];
    step.x = res.x;
    step.y = res.y;
    step.thumb = res.thumb || '';
    markDirty();
    renderSteps();
    toast(`위치를 저장했습니다 (${res.x}, ${res.y})`, 'ok');
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    clearInterval(timer);
    S.picking = false;
  }
}

async function pickFile(button, index) {
  const old = button.textContent;
  button.disabled = true;
  button.textContent = '선택 중…';
  try {
    const res = await api('/api/pick-file', { method: 'POST' });
    if (res.ok && res.path) {
      if (!S.editor?.steps[index]) return;
      S.editor.steps[index].path = res.path;
      markDirty();
      renderSteps();
      toast('프로그램을 골랐습니다.', 'ok');
    } else {
      toast(res.message || '선택이 취소되었습니다.', '');
    }
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    button.disabled = false;
    button.textContent = old;
  }
}

function rerenderStepsIfIdle() {
  const list = $('#stepList');
  if (!S.editor || !list) return;
  const active = document.activeElement;
  if (active && list.contains(active)) return; // 입력 중이면 그대로 둔다
  renderSteps();
}

async function loadWindows(showToast) {
  try {
    const res = await api('/api/windows');
    S.windows = res.windows || [];
    if (showToast) {
      toast(res.ok ? `${S.windows.length}개 창을 찾았습니다.` : (res.message || '창 목록을 읽지 못했습니다.'), res.ok ? 'ok' : 'err');
    }
    rerenderStepsIfIdle();
  } catch (err) {
    if (showToast) toast(err.message, 'err');
  }
}

async function loadProfiles(showToast) {
  try {
    const res = await api('/api/chrome-profiles');
    S.profiles = res.ok ? (res.profiles || []) : [];
    S.profilesMessage = res.message || '';
    if (showToast) {
      toast(res.ok
        ? (S.profiles.length ? `브라우저 프로필 ${S.profiles.length}개를 찾았습니다.` : (res.message || '프로필을 찾지 못했습니다.'))
        : (res.message || '프로필 목록을 읽지 못했습니다.'), res.ok ? 'ok' : 'err');
    }
    rerenderStepsIfIdle();
  } catch (err) {
    S.profiles = [];
    if (showToast) toast(err.message, 'err');
  }
}

/* ------------------------------------------------------------ schedule */
function renderSchedule() {
  const schedule = S.editor?.schedule || { type: 'manual', time: '09:00' };
  $$('#scheduleTypes button').forEach((button) => {
    button.classList.toggle('active', button.dataset.type === schedule.type);
  });
  const detail = $('#scheduleDetail');
  if (schedule.type === 'manual') {
    detail.innerHTML = '<p class="hint">직접 [▶ 지금 실행]을 누를 때만 실행합니다.</p>';
  } else {
    const time = `<label class="small">시각 <input type="time" data-sched="time" value="${esc(schedule.time || '09:00')}"></label>`;
    if (schedule.type === 'daily') {
      detail.innerHTML = time;
    } else if (schedule.type === 'weekly') {
      const days = schedule.days || [0, 1, 2, 3, 4];
      detail.innerHTML = `<div class="days">${DAYS.map((name, index) => `<button class="day-btn ${days.includes(index) ? 'active' : ''}" data-day="${index}">${name}</button>`).join('')}</div>${time}`;
    } else if (schedule.type === 'monthly') {
      detail.innerHTML = `<label class="small">매월 <input type="number" min="1" max="31" data-sched="day" value="${Number(schedule.day) || 1}"> 일</label>${time}`;
    }
  }
  updateScheduleSummary();
}

function updateScheduleSummary() {
  const schedule = S.editor?.schedule || { type: 'manual' };
  const target = $('#scheduleSummary');
  if (schedule.type === 'manual') {
    target.textContent = '직접 누를 때만 실행합니다.';
  } else if (schedule.type === 'daily') {
    target.textContent = `매일 ${schedule.time || '09:00'}에 자동으로 실행합니다.`;
  } else if (schedule.type === 'weekly') {
    const days = (schedule.days || []).slice().sort().map((index) => DAYS[index]).join('·');
    target.textContent = `매주 ${days} ${schedule.time || '09:00'}에 자동으로 실행합니다.`;
  } else {
    target.textContent = `매월 ${schedule.day || 1}일 ${schedule.time || '09:00'}에 자동으로 실행합니다.`;
  }
}

function onScheduleType(event) {
  const button = event.target.closest('[data-type]');
  if (!button || !S.editor) return;
  S.editor.schedule.type = button.dataset.type;
  if (!S.editor.schedule.time) S.editor.schedule.time = '09:00';
  markDirty();
  renderSchedule();
}

function onScheduleDetail(event) {
  const input = event.target;
  if (!S.editor) return;
  if (input.dataset.sched === 'time') S.editor.schedule.time = input.value || '09:00';
  if (input.dataset.sched === 'day') S.editor.schedule.day = Math.min(31, Math.max(1, Number(input.value) || 1));
  markDirty();
  updateScheduleSummary();
}

function onScheduleDetailClick(event) {
  const day = event.target.closest('[data-day]');
  if (!day || !S.editor) return;
  const index = Number(day.dataset.day);
  const days = new Set(S.editor.schedule.days || []);
  if (days.has(index)) days.delete(index); else days.add(index);
  if (!days.size) days.add(index);
  S.editor.schedule.days = Array.from(days).sort();
  markDirty();
  renderSchedule();
}

/* ------------------------------------------------------------ save/delete */
function newStep(type) {
  const base = { type, description: '', enabled: true };
  switch (type) {
    case 'open_url': return { ...base, url: '', browser: 'auto', profile: '', profileName: '' };
    case 'focus_window': return { ...base, window: '', maximize: true };
    case 'screen_click': return { ...base, x: 0, y: 0, button: 'left' };
    case 'mouse_scroll': return { ...base, clicks: -3, delta: -360, x: null, y: null };
    case 'type_text': return { ...base, text: '', secretRef: '', method: 'paste' };
    case 'key_press': return { ...base, keys: 'Enter' };
    case 'wait': return { ...base, ms: 3000 };
    case 'pause': return { ...base, message: '로그인·인증서 입력을 마친 뒤 [계속하기]를 눌러 주세요.', timeoutSec: 600 };
    case 'launch_app': return { ...base, path: '', args: '', wait: false };
    case 'download_url': return { ...base, url: '', filename: '' };
    default: return { ...base, ms: 1000 };
  }
}

async function saveTask(options = {}) {
  if (!S.editor) return false;
  const name = ($('#fName').value || '').trim();
  if (!name) { toast('작업 이름을 먼저 적어 주세요.', 'err'); $('#fName').focus(); return false; }
  if (!S.editor.steps.length) { toast('단계를 하나 이상 추가해 주세요.', 'err'); return false; }
  const emptyClick = S.editor.steps.some((step) => step.type === 'screen_click' && (Number(step.x) || 0) === 0 && (Number(step.y) || 0) === 0);
  if (emptyClick && !confirm('위치를 아직 찍지 않은 클릭 단계가 있습니다.\n저장은 되지만, 실행할 때 그 단계에서 멈춥니다. 그래도 저장할까요?')) return false;

  const payload = {
    name,
    note: ($('#fNote').value || '').trim(),
    steps: S.editor.steps.map((step) => {
      const copy = { ...step };
      delete copy._secretMode;
      return copy;
    }),
    schedule: S.editor.schedule,
    timeoutSeconds: Math.max(60, Math.round((Number($('#fTimeout').value) || 10) * 60)),
    enabled: S.editor.enabled !== false,
  };
  const editing = Boolean(S.editingId);
  try {
    const res = editing
      ? await api(`/api/tasks/${S.editingId}`, { method: 'PUT', body: payload })
      : await api('/api/tasks', { method: 'POST', body: payload });
    if (!res.ok) { toast(res.message || '저장하지 못했습니다.', 'err'); return false; }
    closeModal('editorModal');
    if (!(options && options.quiet)) {
      toast(editing ? '작업을 저장했습니다.' : '새 작업을 만들었습니다.', 'ok');
    }
    await refresh(true);
    return true;
  } catch (err) { toast(err.message, 'err'); return false; }
}

async function deleteEditingTask() {
  if (!S.editingId) return;
  const task = (S.data?.tasks || []).find((item) => item.id === S.editingId);
  if (!confirm(`'${task?.name || '이 작업'}'을(를) 삭제할까요?\n삭제하면 되돌릴 수 없습니다.`)) return;
  try {
    await api(`/api/tasks/${S.editingId}`, { method: 'DELETE' });
    closeModal('editorModal');
    toast('작업을 삭제했습니다.', 'ok');
    await refresh(true);
  } catch (err) { toast(err.message, 'err'); }
}

/* ------------------------------------------------------------ settings */
function openSettings() {
  const data = S.data;
  if (!data) return;
  $('#sAutostart').checked = Boolean(data.settings?.autostart);
  $('#sMinimize').checked = Boolean(data.settings?.minimizeToTray);
  $('#sGrace').value = data.settings?.graceMinutes ?? 15;
  $('#sVersion').textContent = data.version || version;
  $('#sData').textContent = data.dataDir || '-';
  $('#sPlatform').textContent = data.windowsPc ? 'Windows (모든 기능 사용 가능)' : `${data.platform} (미리보기)`;
  renderSecrets();
  openModal('settingsModal');
}

function renderSecrets() {
  const items = S.data?.secrets || [];
  const box = $('#secretList');
  if (!items.length) {
    box.innerHTML = '<p class="hint">등록된 비밀번호가 없습니다.</p>';
    return;
  }
  box.innerHTML = items.map((item) => `<div class="secret-row">
    <span>🔒</span><b>${esc(item.name)}</b>
    <span class="ok">${item.hasValue ? '등록됨' : '비어 있음'}</span>
    <button class="chip" data-secret-del="${esc(item.name)}">삭제</button>
  </div>`).join('');
  $$('[data-secret-del]', box).forEach((button) => {
    button.onclick = async () => {
      if (!confirm(`'${button.dataset.secretDel}' 비밀번호를 삭제할까요?`)) return;
      try {
        await api(`/api/secrets/${encodeURIComponent(button.dataset.secretDel)}`, { method: 'DELETE' });
        await refresh(true);
        renderSecrets();
        toast('삭제했습니다.', 'ok');
      } catch (err) { toast(err.message, 'err'); }
    };
  });
}

async function saveSecret() {
  const name = ($('#secretName').value || '').trim();
  const value = $('#secretValue').value;
  if (!name) { toast('비밀번호 이름을 적어 주세요.', 'err'); return; }
  if (!value) { toast('비밀번호 값을 적어 주세요.', 'err'); return; }
  try {
    const res = await api('/api/secrets', { method: 'POST', body: { name, value } });
    if (!res.ok) { toast(res.message || '등록하지 못했습니다.', 'err'); return; }
    $('#secretName').value = '';
    $('#secretValue').value = '';
    await refresh(true);
    renderSecrets();
    toast('비밀번호를 등록했습니다.', 'ok');
  } catch (err) { toast(err.message, 'err'); }
}

async function saveSettings() {
  try {
    const res = await api('/api/settings', {
      method: 'POST',
      body: {
        autostart: $('#sAutostart').checked,
        minimizeToTray: $('#sMinimize').checked,
        graceMinutes: Number($('#sGrace').value) || 15,
      },
    });
    if (!res.ok) { toast(res.message || '설정을 저장하지 못했습니다.', 'err'); return; }
    closeModal('settingsModal');
    toast('설정을 저장했습니다.', 'ok');
    await refresh(true);
  } catch (err) { toast(err.message, 'err'); }
}

/* ------------------------------------------------------------ import/export/folders */
function openExportModal() {
  const tasks = S.data?.tasks || [];
  if (!tasks.length) {
    toast('내보낼 작업이 아직 없습니다.', 'err');
    return;
  }
  if (tasks.length === 1) {
    exportTasks([tasks[0].id], tasks[0].name);
    return;
  }
  $('#exportTaskList').innerHTML = tasks.map((t) => `
    <label class="row" style="padding:8px 10px;border:1px solid var(--line, #e5e7eb);border-radius:10px;cursor:pointer;gap:10px;align-items:center">
      <input type="checkbox" value="${esc(t.id)}" checked>
      <span style="font-weight:600">${esc(t.name)}</span>
      <span class="muted" style="font-size:12px;margin-left:auto">${(t.steps || []).length}단계</span>
    </label>
  `).join('');
  openModal('exportModal');
}

async function confirmExportModal() {
  const ids = $$('#exportTaskList input[type="checkbox"]:checked').map((c) => c.value);
  if (!ids.length) {
    toast('내보낼 작업을 하나 이상 선택해 주세요.', 'err');
    return;
  }
  closeModal('exportModal');
  const label = ids.length === 1
    ? ((S.data?.tasks || []).find((t) => t.id === ids[0])?.name || '')
    : `${ids.length}개`;
  await exportTasks(ids, label);
}

async function exportTasks(ids = null, label = '') {
  try {
    const query = Array.isArray(ids) && ids.length ? `?ids=${encodeURIComponent(ids.join(','))}` : '';
    const res = await fetch(`/api/export${query}`, { headers: { 'X-Wony-Token': token } });
    if (!res.ok) throw new Error('내보내기에 실패했습니다.');
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    const now = new Date();
    const datePart = `${now.getFullYear()}${String(now.getMonth() + 1).padStart(2, '0')}${String(now.getDate()).padStart(2, '0')}`;
    const safeLabel = label ? `-${String(label).replace(/[\\/:*?"<>|]/g, '_').slice(0, 30)}` : '';
    anchor.href = url;
    anchor.download = `wony-tasks${safeLabel}-${datePart}.json`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
    toast(label ? `'${label}' 작업을 파일로 내보냈습니다.` : '작업을 파일로 내보냈습니다.', 'ok');
  } catch (err) { toast(err.message, 'err'); }
}

async function importTasks(event) {
  const file = event.target.files?.[0];
  if (!file) return;
  try {
    const text = await file.text();
    const res = await api('/api/import', { method: 'POST', raw: text });
    toast(res.message || `${res.added?.length || 0}개 작업을 가져왔습니다.`, res.ok ? 'ok' : 'err');
    await refresh(true);
  } catch (err) { toast(err.message, 'err'); }
  finally { event.target.value = ''; }
}

async function openFolder(which) {
  try {
    const res = await api('/api/open-folder', { method: 'POST', body: { which } });
    if (!res.ok) toast(res.message || '폴더를 열지 못했습니다.', 'err');
  } catch (err) { toast(err.message, 'err'); }
}

async function quitApp() {
  if (!confirm('WonyAutoRunner를 종료할까요?\n예약된 작업도 함께 멈춥니다.')) return;
  try {
    await api('/api/quit', { method: 'POST' });
    toast('종료합니다. 잠시만 기다려 주세요.', 'ok');
    setTimeout(() => window.close(), 800);
  } catch (err) { toast(err.message, 'err'); }
}

/* ------------------------------------------------------------ 녹화 */
const RECORD_TIPS = {
  active: '녹화 중입니다. 평소처럼 클릭하고 입력한 뒤 [F9]를 누르세요.',
};

async function openRecord(append) {
  if (append && !S.editor) return;
  S.recordAppend = Boolean(append);
  $('#recordAppendNote').classList.toggle('hidden', !append);
  $('#rUrl').value = '';
  $('#rWaits').checked = true;
  $('#btnStartRecord').disabled = false;
  $('#btnStartRecord').textContent = append ? '🔴 녹화 시작 (이어 붙이기)' : '🔴 녹화 시작';
  $('#rProfile').innerHTML = browserOptions({ browser: 'auto' });
  openModal('recordModal');
  await loadProfiles(false);
  $('#rProfile').innerHTML = browserOptions({ browser: 'auto' });
  setTimeout(() => $('#rUrl').focus(), 80);
}

function recordProfileChoice() {
  const value = $('#rProfile').value || 'auto';
  if (value === 'auto') return { browser: 'auto', profile: '', profileName: '' };
  const cut = value.indexOf('|');
  const browser = cut === -1 ? value : value.slice(0, cut);
  const profile = cut === -1 ? '' : value.slice(cut + 1);
  const match = (S.profiles || []).find((item) => item.browser === browser && item.dir === profile);
  return { browser, profile, profileName: match ? match.label : profile };
}

async function startRecording() {
  const button = $('#btnStartRecord');
  const choice = recordProfileChoice();
  button.disabled = true;
  button.textContent = '시작하는 중…';
  try {
    const res = await api('/api/record/start', {
      method: 'POST',
      body: {
        url: ($('#rUrl').value || '').trim(),
        browser: choice.browser,
        profile: choice.profile,
        profileName: choice.profileName,
        recordWaits: $('#rWaits').checked,
        append: S.recordAppend,
      },
    });
    if (!res.ok) {
      toast(res.message || '녹화를 시작하지 못했습니다.', 'err');
      return;
    }
    S.recording = true;
    S.recordSession = res.session || 0;
    closeModal('recordModal');
    renderRecordBar(res);
    if (res.opened) toast(res.opened, 'ok');
    else toast(RECORD_TIPS.active, 'ok');
    if (S.recordAppend) setRecordAddState(true);
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    button.disabled = false;
    button.textContent = S.recordAppend ? '🔴 녹화 시작 (이어 붙이기)' : '🔴 녹화 시작';
  }
}

function setRecordAddState(recording) {
  const button = $('#btnRecordAdd');
  if (!button) return;
  button.disabled = Boolean(recording);
  button.textContent = recording ? '🔴 녹화 중… (F9로 끝내기)' : '🔴 녹화해서 추가';
}

async function stopRecording() {
  const button = $('#btnStopRecord');
  button.disabled = true;
  try {
    const res = await api('/api/record/stop', { method: 'POST' });
    S.recording = false;
    renderRecordBar(null);
    if (!res.ok) {
      toast(res.message || '녹화를 끝내지 못했습니다.', 'err');
      return;
    }
    const session = res.session || 0;
    const already = Boolean(session) && session === S.recordHandled;
    if (session) S.recordHandled = session;
    if (!already) applyRecorded(res.steps || [], res);
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    button.disabled = false;
  }
}

function renderRecordBar(status) {
  const bar = $('#recordBar');
  if (!status || !status.active) {
    bar.classList.add('hidden');
    setRecordAddState(false);
    return;
  }
  bar.classList.remove('hidden');
  $('#recordMode').textContent = status.append
    ? '편집 중인 작업 맨 뒤에 이어 붙입니다.'
    : '녹화한 동작을 하나의 새 작업으로 만듭니다.';
  $('#recordCount').textContent = `${status.stepCount || 0}개 동작`;
  const steps = status.steps || [];
  const last = steps[steps.length - 1];
  $('#recordLast').textContent = last ? stepSummary(last) : '아직 기록된 동작이 없습니다.';
}

/* 2초 폴링으로 녹화 상태가 바뀌었는지 살핀다 — F9로 끝낸 경우도 여기서 잡는다. */
function syncRecorder(status) {
  if (!status) { renderRecordBar(null); return; }
  if (status.active) {
    S.recording = true;
    S.recordSession = status.session || S.recordSession;
    renderRecordBar(status);
    if (status.append) setRecordAddState(true);
    return;
  }
  if (S.recording) {
    // 우리가 [끝내기]를 누른 게 아니라 F9 로 끝났다 — 결과를 그대로 받아 온다.
    S.recording = false;
    renderRecordBar(null);
    const session = status.session || S.recordSession;
    if (session && session === S.recordHandled) return;
    S.recordHandled = session;
    applyRecorded(status.steps || [], status);
    return;
  }
  renderRecordBar(null);
}

function applyRecorded(steps, status) {
  setRecordAddState(false);
  if (!steps.length) {
    toast('녹화된 동작이 없습니다. 다시 한 번 천천히 해 보세요.', '');
    return;
  }
  const appended = Boolean(status && status.append) && Boolean(S.editor);
  if (appended) {
    S.editor.steps.push(...clone(steps));
    markDirty();
    renderSteps();
    toast(`녹화한 ${steps.length}개 동작을 이 작업 맨 뒤에 붙였습니다. [저장]을 눌러 주세요.`, 'ok');
    return;
  }
  let name = '녹화한 작업';
  if (status && status.url) {
    try { name = `${hostOf(status.url)} 녹화`; } catch (_e) { name = '녹화한 작업'; }
  }
  openEditor({
    name,
    note: '녹화로 만든 작업 — 단계 이름과 예약을 확인한 뒤 저장하세요.',
    steps: clone(steps),
    schedule: { type: 'manual', time: '09:00' },
  });
  S.editorDirty = true;
  toast(`녹화한 ${steps.length}개 동작을 편집 창에 채웠습니다. 이름을 정하고 [저장]을 눌러 주세요.`, 'ok');
}

/* ------------------------------------------------------------ modal */
function openModal(id) {
  $('#' + id).classList.remove('hidden');
  document.body.style.overflow = 'hidden';
}
function closeModal(id) {
  $('#' + id).classList.add('hidden');
  document.body.style.overflow = '';
  if (id === 'editorModal') { S.editingId = null; S.editor = null; S.editorDirty = false; }
}

/* 닫기 요청 — 편집 창에 저장하지 않은 변경이 있으면 한 번 물어본다. */
function requestClose(id) {
  if (id === 'editorModal' && S.editorDirty) {
    if (!confirm('저장하지 않은 변경 사항이 있습니다. 닫을까요?')) return;
  }
  closeModal(id);
}

document.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape') return;
  const open = $$('.modal').find((modal) => !modal.classList.contains('hidden'));
  if (open) requestClose(open.id);
});
