/* WonyAutoRunner – 클릭/입력 녹화 스크립트
 * context.expose_binding("__wonyBridge") 로 파이썬과 연결해 사용한다.
 * 페이지가 바뀌어도 add_init_script 로 다시 심긴다.
 */
(function () {
  if (window.__WONY_REC_INSTALLED__) return;
  window.__WONY_REC_INSTALLED__ = true;
  var IS_TOP = window.top === window.self; // iframe 안에서도 기록하되 안내판은 최상위에만

  var HOST_ID = "__wony_rec_host__";
  var count = 0;
  var lastClickKey = "";
  var lastClickAt = 0;
  var finished = false;

  function bridge(payload) {
    try {
      if (typeof window.__wonyBridge === "function") {
        window.__wonyBridge(JSON.stringify(payload));
      }
    } catch (e) {}
  }

  function cssEscape(value) {
    if (window.CSS && window.CSS.escape) return window.CSS.escape(value);
    return String(value).replace(/[^a-zA-Z0-9_-]/g, function (ch) {
      return "\\" + ch;
    });
  }

  function isUnique(selector) {
    try {
      return document.querySelectorAll(selector).length === 1;
    } catch (e) {
      return false;
    }
  }

  function selectorFor(el) {
    if (!el || el.nodeType !== 1) return null;
    if (el.id && isUnique("#" + cssEscape(el.id))) return "#" + cssEscape(el.id);
    var attrs = ["data-testid", "data-test-id", "data-qa", "data-cy", "name", "aria-label", "placeholder"];
    for (var i = 0; i < attrs.length; i++) {
      var attr = attrs[i];
      var val = el.getAttribute && el.getAttribute(attr);
      if (val && val.length < 120) {
        var sel = el.tagName.toLowerCase() + "[" + attr + '="' + String(val).replace(/"/g, '\\"') + '"]';
        if (isUnique(sel)) return sel;
      }
    }
    var parts = [];
    var node = el;
    var depth = 0;
    while (node && node.nodeType === 1 && depth < 8) {
      var part = node.tagName.toLowerCase();
      var parent = node.parentElement;
      if (parent) {
        var same = [];
        for (var c = 0; c < parent.children.length; c++) {
          if (parent.children[c].tagName === node.tagName) same.push(parent.children[c]);
        }
        if (same.length > 1) part += ":nth-of-type(" + (same.indexOf(node) + 1) + ")";
      }
      parts.unshift(part);
      var candidate = parts.join(" > ");
      if (isUnique(candidate)) return candidate;
      node = parent;
      depth++;
    }
    return parts.join(" > ");
  }

  function describe(el) {
    if (!el) return "";
    var text = (el.innerText || el.value || el.getAttribute && el.getAttribute("aria-label") || "").trim();
    text = text.replace(/\s+/g, " ").slice(0, 60);
    var tag = (el.tagName || "").toLowerCase();
    return text ? tag + " · " + text : tag;
  }

  function bump() {
    count++;
    var label = document.getElementById(HOST_ID);
    if (label && label.shadowRoot) {
      var counter = label.shadowRoot.getElementById("wony-count");
      if (counter) counter.textContent = count + "단계 기록됨";
    }
  }

  function frameInfo() {
    var info = {};
    if (IS_TOP) return info;
    try {
      info.frameUrl = location.href;
    } catch (e) {}
    try {
      if (window.frameElement) {
        var fs = selectorFor(window.frameElement);
        if (fs) info.frameSelector = fs;
      }
    } catch (e) {} // 교차 출처(은행) iframe 이면 frameElement 접근 불가 → frameUrl 사용
    return info;
  }

  function pushStep(step) {
    if (finished) return;
    var info = frameInfo();
    for (var key in info) step[key] = info[key];
    step.ts = Date.now();
    bridge({ kind: "step", step: step });
    bump();
  }

  function inOurUi(el) {
    while (el) {
      if (el.id === HOST_ID) return true;
      el = el.parentElement || (el.getRootNode && el.getRootNode().host);
    }
    return false;
  }

  document.addEventListener(
    "click",
    function (ev) {
      var el = ev.target;
      if (!el || inOurUi(el)) return;
      var tag = (el.tagName || "").toLowerCase();
      if (tag === "html" || tag === "body") return;
      var selector = selectorFor(el);
      if (!selector) return;
      var key = selector + "|" + (el.innerText || "").slice(0, 30);
      var now = Date.now();
      if (key === lastClickKey && now - lastClickAt < 700) return; // 더블클릭 중복 제거
      lastClickKey = key;
      lastClickAt = now;
      pushStep({ type: "click", selector: selector, description: describe(el) });
    },
    true
  );

  document.addEventListener(
    "change",
    function (ev) {
      var el = ev.target;
      if (!el || inOurUi(el)) return;
      var tag = (el.tagName || "").toLowerCase();
      var selector = selectorFor(el);
      if (!selector) return;
      if (tag === "select") {
        pushStep({ type: "select", selector: selector, value: el.value, description: describe(el) });
        return;
      }
      if (tag === "input" || tag === "textarea") {
        var type = (el.getAttribute("type") || "text").toLowerCase();
        if (type === "checkbox" || type === "radio" || type === "file" || type === "submit" || type === "button") return;
        var secret = type === "password";
        pushStep({
          type: "fill",
          selector: selector,
          value: el.value,
          secret: secret,
          description: (secret ? "비밀번호 입력" : describe(el)) + (el.value ? "" : " (비움)")
        });
      }
    },
    true
  );

  document.addEventListener(
    "keydown",
    function (ev) {
      if (ev.key !== "Enter" || ev.isComposing) return;
      var el = ev.target;
      if (!el || inOurUi(el)) return;
      var tag = (el.tagName || "").toLowerCase();
      if (tag !== "input" && tag !== "textarea") return;
      var selector = selectorFor(el);
      pushStep({ type: "press", selector: selector, key: "Enter", description: "Enter 키" });
    },
    true
  );

  // ---- 화면 안내판 (shadow DOM 으로 페이지 스타일과 분리) ----
  function buildUi() {
    if (!IS_TOP) return;
    if (document.getElementById(HOST_ID)) return;
    if (!document.body) return;
    var host = document.createElement("div");
    host.id = HOST_ID;
    host.style.cssText = "position:fixed;left:16px;bottom:16px;z-index:2147483647;";
    var root = host.attachShadow({ mode: "open" });
    root.innerHTML =
      '<style>' +
      ".panel{font-family:'Malgun Gothic',system-ui,sans-serif;background:#111827;color:#f9fafb;border-radius:14px;" +
      "box-shadow:0 10px 30px rgba(0,0,0,.35);padding:14px 16px;min-width:250px;font-size:13px;line-height:1.5}" +
      ".title{font-weight:700;font-size:14px;display:flex;align-items:center;gap:8px}" +
      ".dot{width:9px;height:9px;border-radius:50%;background:#ef4444;animation:pulse 1.2s infinite}" +
      "@keyframes pulse{0%,100%{opacity:1}50%{opacity:.25}}" +
      ".hint{color:#9ca3af;margin:6px 0 10px;font-size:12px}" +
      ".row{display:flex;gap:8px;justify-content:flex-end}" +
      "button{cursor:pointer;border:0;border-radius:8px;padding:7px 12px;font-size:12px;font-weight:700;font-family:inherit}" +
      ".save{background:#2563eb;color:#fff}.cancel{background:#374151;color:#e5e7eb}" +
      "</style>" +
      '<div class="panel"><div class="title"><span class="dot"></span>동작 녹화 중</div>' +
      '<div class="hint">평소처럼 클릭하고 입력하세요. 다 하셨으면 <b>저장</b>을 누르세요.</div>' +
      '<div id="wony-count" style="font-weight:700;margin-bottom:10px">0단계 기록됨</div>' +
      '<div class="row"><button class="cancel" id="wony-cancel">취소</button>' +
      '<button class="save" id="wony-save">저장</button></div></div>';
    document.body.appendChild(host);
    root.getElementById("wony-save").addEventListener("click", function () {
      finished = true;
      bridge({ kind: "action", action: "save" });
      host.remove();
    });
    root.getElementById("wony-cancel").addEventListener("click", function () {
      finished = true;
      bridge({ kind: "action", action: "cancel" });
      host.remove();
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", buildUi, { once: true });
  } else {
    buildUi();
  }
  window.addEventListener("load", buildUi, { once: true });
})();
