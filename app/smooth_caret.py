"""给页面里的文本输入框加平滑光标（Streamlit 自定义组件）。

用 st.iframe 加载一段同源脚本，脚本在父页面里：
- 隐藏原生光标，按 selection 位置摆放一个 1px 宽的自定义光标层；
- 光标移动用 75ms 的 transform 缓动，首次出现时不滑动；
- 监听 selectionchange、输入法组合、滚动和尺寸变化；
- prefers-reduced-motion / forced-colors 下回退原生光标。
"""

SMOOTH_CARET_HTML = """<!doctype html>
<html><head><meta charset="utf-8"></head><body>
<script>
(function () {
  "use strict";
  var win, doc;
  try { win = window.parent; doc = win.document; } catch (e) { return; }
  if (!win || !doc || !doc.body) return;
  if (win.__dqSmoothCaret) return;

  var state = {
    el: null,
    visible: false,
    composing: false,
    observer: null,
    raf: 0
  };
  win.__dqSmoothCaret = state;

  var motionQuery = win.matchMedia ? win.matchMedia("(prefers-reduced-motion: reduce)") : null;
  var forcedQuery = win.matchMedia ? win.matchMedia("(forced-colors: active)") : null;

  function fallbackMode() {
    return !!(motionQuery && motionQuery.matches) || !!(forcedQuery && forcedQuery.matches);
  }

  var TEXT_INPUT_TYPES = { text: true, search: true, url: true, tel: true };

  function isSupported(el) {
    if (!el || el.nodeType !== 1) return false;
    var tag = el.tagName;
    if (tag === "TEXTAREA") return !el.disabled && !el.readOnly;
    if (tag === "INPUT") {
      var type = (el.getAttribute("type") || "text").toLowerCase();
      return !!TEXT_INPUT_TYPES[type] && !el.disabled && !el.readOnly;
    }
    if (el.isContentEditable) return el.getAttribute("aria-disabled") !== "true";
    return false;
  }

  // ---------- 样式 ----------
  var style = doc.getElementById("dq-smooth-caret-style");
  if (!style) {
    style = doc.createElement("style");
    style.id = "dq-smooth-caret-style";
    (doc.head || doc.documentElement).appendChild(style);
  }
  style.textContent = [
    ".dq-smooth-caret-on textarea:not(:disabled):not([readonly]),",
    ".dq-smooth-caret-on input:not(:disabled):not([readonly]):not([type]),",
    '.dq-smooth-caret-on input:not(:disabled):not([readonly])[type="text" i],',
    '.dq-smooth-caret-on input:not(:disabled):not([readonly])[type="search" i],',
    '.dq-smooth-caret-on input:not(:disabled):not([readonly])[type="url" i],',
    '.dq-smooth-caret-on input:not(:disabled):not([readonly])[type="tel" i],',
    '.dq-smooth-caret-on [contenteditable="true" i]:not([aria-disabled="true"]),',
    '.dq-smooth-caret-on [contenteditable="plaintext-only" i]:not([aria-disabled="true"]) {',
    "  caret-color: transparent !important;",
    "}",
    "#dq-smooth-caret {",
    "  position: fixed; left: 0; top: 0; width: 1px; height: 16px; margin: 0; padding: 0;",
    "  border: 0; border-radius: 1px; background: #1D4ED8; opacity: 0;",
    "  pointer-events: none; user-select: none; -webkit-user-select: none;",
    "  z-index: 2147483647; will-change: transform; contain: layout style;",
    "}",
    "#dq-smooth-caret.dq-caret-visible { opacity: 1; }",
    "#dq-smooth-caret.dq-caret-moving { transition: transform 75ms cubic-bezier(.22, 1, .36, 1); }"
  ].join("\\n");

  var caret = doc.createElement("div");
  caret.id = "dq-smooth-caret";
  caret.setAttribute("aria-hidden", "true");
  doc.body.appendChild(caret);

  var mirror = doc.createElement("div");
  mirror.setAttribute("aria-hidden", "true");
  mirror.style.cssText =
    "position:fixed;left:-99999px;top:0;visibility:hidden;pointer-events:none;" +
    "z-index:-1;margin:0;border:0;box-sizing:border-box;overflow:hidden;" +
    "white-space:pre-wrap;overflow-wrap:break-word;word-break:break-word;";
  doc.body.appendChild(mirror);

  // ---------- 文字位置计算 ----------
  function lineHeightOf(el) {
    var cs = win.getComputedStyle(el);
    var lh = parseFloat(cs.lineHeight);
    if (!isFinite(lh) || lh <= 0) lh = (parseFloat(cs.fontSize) || 16) * 1.2;
    return lh;
  }

  function syncMirror(el, isInput) {
    var cs = win.getComputedStyle(el);
    var s = mirror.style;
    s.fontFamily = cs.fontFamily;
    s.fontSize = cs.fontSize;
    s.fontWeight = cs.fontWeight;
    s.fontStyle = cs.fontStyle;
    s.fontVariant = cs.fontVariant;
    s.letterSpacing = cs.letterSpacing;
    s.wordSpacing = cs.wordSpacing;
    s.lineHeight = cs.lineHeight;
    s.textTransform = cs.textTransform;
    s.textIndent = cs.textIndent;
    s.paddingTop = cs.paddingTop;
    s.paddingRight = cs.paddingRight;
    s.paddingBottom = cs.paddingBottom;
    s.paddingLeft = cs.paddingLeft;
    s.borderWidth = "0";
    s.boxSizing = "border-box";
    s.height = "auto";
    if (isInput) {
      s.whiteSpace = "pre";
      s.width = "auto";
    } else {
      s.whiteSpace = "pre-wrap";
      s.overflowWrap = cs.overflowWrap;
      s.wordBreak = cs.wordBreak;
      s.width = (el.clientWidth || el.offsetWidth) + "px";
    }
  }

  function measureOffset(el, textBefore, isInput) {
    syncMirror(el, isInput);
    mirror.textContent = "";
    mirror.appendChild(doc.createTextNode(textBefore));
    var marker = doc.createElement("span");
    marker.textContent = "\\u200b";
    mirror.appendChild(marker);
    var mr = mirror.getBoundingClientRect();
    var kr = marker.getBoundingClientRect();
    return { dx: kr.left - mr.left, dy: kr.top - mr.top, h: kr.height || lineHeightOf(el) };
  }

  function boxMetrics(el) {
    var cs = win.getComputedStyle(el);
    var r = el.getBoundingClientRect();
    return {
      cs: cs,
      r: r,
      bL: parseFloat(cs.borderLeftWidth) || 0,
      bR: parseFloat(cs.borderRightWidth) || 0,
      bT: parseFloat(cs.borderTopWidth) || 0,
      bB: parseFloat(cs.borderBottomWidth) || 0,
      pL: parseFloat(cs.paddingLeft) || 0,
      pR: parseFloat(cs.paddingRight) || 0
    };
  }

  function computeForTextarea(el) {
    var pos, end;
    try { pos = el.selectionStart; end = el.selectionEnd; } catch (e) { return null; }
    if (pos == null) return null;
    if (pos !== end) {
      if (!state.composing) return null; // 选中文字时让原生选区高亮，不显示光标
      pos = end; // 组合输入期间即使有选区也把光标放在选区末尾并保持可见
    }
    var m = boxMetrics(el);
    var off = measureOffset(el, (el.value || "").slice(0, pos), false);
    var x = m.r.left + m.bL + off.dx - (el.scrollLeft || 0);
    var y = m.r.top + m.bT + off.dy - (el.scrollTop || 0);
    var h = off.h || lineHeightOf(el);
    var left = m.r.left + m.bL;
    var right = m.r.right - m.bR;
    var top = m.r.top + m.bT;
    var bottom = m.r.bottom - m.bB;
    if (x < left - 0.5 || x > right + 0.5 || y + h <= top + 0.5 || y >= bottom - 0.5) return null;
    return { x: x, y: y, h: h };
  }

  function computeForInput(el) {
    var pos, end;
    try { pos = el.selectionStart; end = el.selectionEnd; } catch (e) { return null; }
    if (pos == null) return null;
    if (pos !== end) {
      if (!state.composing) return null;
      pos = end;
    }
    var m = boxMetrics(el);
    var off = measureOffset(el, (el.value || "").slice(0, pos), true);
    var x = m.r.left + m.bL + off.dx - (el.scrollLeft || 0);
    var h = off.h || lineHeightOf(el);
    var pT = parseFloat(m.cs.paddingTop) || 0;
    var pB = parseFloat(m.cs.paddingBottom) || 0;
    var contentH = (el.clientHeight || m.r.height - m.bT - m.bB) - pT - pB;
    var y = m.r.top + m.bT + pT + Math.max(0, (contentH - h) / 2);
    var left = m.r.left + m.bL;
    var right = m.r.right - m.bR;
    var top = m.r.top + m.bT;
    var bottom = m.r.bottom - m.bB;
    if (x < left - 0.5 || x > right + 0.5 || y + h <= top + 0.5 || y >= bottom - 0.5) return null;
    return { x: x, y: y, h: h };
  }

  function computeForContentEditable(el) {
    var sel = win.getSelection ? win.getSelection() : null;
    if (!sel || !sel.rangeCount) return null;
    var range = sel.getRangeAt(0);
    if (!range.collapsed) {
      if (!state.composing) return null;
      var endRange = range.cloneRange();
      endRange.collapse(false);
      range = endRange;
    }
    var node = range.startContainer;
    if (!el.contains(node) && node !== el) return null;
    var rr = null;
    var rects = range.getClientRects();
    if (rects && rects.length) rr = rects[0];
    if (!rr || (rr.width === 0 && rr.height === 0)) {
      var rb = range.getBoundingClientRect();
      if (rb && (rb.width || rb.height)) rr = rb;
    }
    var h = lineHeightOf(el);
    if (!rr) {
      var er = el.getBoundingClientRect();
      var cs = win.getComputedStyle(el);
      var fallback = {
        x: er.left + (parseFloat(cs.paddingLeft) || 0),
        y: er.top + (parseFloat(cs.paddingTop) || 0),
        h: h
      };
      return fallback;
    }
    var host = el.getBoundingClientRect();
    var ch = rr.height || h;
    if (rr.left < host.left - 0.5 || rr.left > host.right + 0.5 || rr.top + ch <= host.top + 0.5 || rr.top >= host.bottom - 0.5) {
      return null;
    }
    return { x: rr.left, y: rr.top, h: ch };
  }

  // ---------- 显示与动画 ----------
  function hideCaret() {
    if (state.visible) {
      caret.classList.remove("dq-caret-visible");
      state.visible = false;
    }
  }

  function placeCaret(x, y, h, animate) {
    if (!isFinite(x) || !isFinite(y) || !isFinite(h)) { hideCaret(); return; }
    if (!animate) caret.classList.remove("dq-caret-moving");
    caret.style.transform = "translate3d(" + x.toFixed(2) + "px," + y.toFixed(2) + "px,0)";
    caret.style.height = h.toFixed(2) + "px";
    if (!animate) {
      // 首次出现/切换输入框时先不带过渡落位，下一次移动才做 75ms 缓动
      void caret.offsetHeight;
      caret.classList.add("dq-caret-moving");
    }
    caret.classList.add("dq-caret-visible");
    state.visible = true;
  }

  function observeSize(el) {
    if (!win.ResizeObserver) return;
    if (!state.observer) state.observer = new win.ResizeObserver(function () { schedule(); });
    state.observer.disconnect();
    if (el) state.observer.observe(el);
  }

  function update() {
    if (fallbackMode()) {
      doc.documentElement.classList.remove("dq-smooth-caret-on");
      hideCaret();
      return;
    }
    if (!doc.hasFocus()) {
      hideCaret();
      return;
    }
    // 页面重绘可能把节点从 body 里移走，这里兜底重新挂载
    if (doc.body && !doc.body.contains(caret)) doc.body.appendChild(caret);
    if (doc.body && !doc.body.contains(mirror)) doc.body.appendChild(mirror);
    var host = doc.head || doc.documentElement;
    if (host && !host.contains(style)) host.appendChild(style);
    var el = doc.activeElement;
    if (!isSupported(el)) {
      state.el = null;
      hideCaret();
      return;
    }
    var pos = null;
    if (el.tagName === "TEXTAREA") pos = computeForTextarea(el);
    else if (el.tagName === "INPUT") pos = computeForInput(el);
    else pos = computeForContentEditable(el);
    if (!pos) { hideCaret(); return; }
    var sameTarget = state.el === el;
    if (!sameTarget) {
      state.el = el;
      observeSize(el);
    }
    placeCaret(pos.x, pos.y, pos.h, sameTarget && state.visible);
  }

  function schedule() {
    if (state.raf) return;
    state.raf = win.requestAnimationFrame(function () {
      state.raf = 0;
      update();
    });
  }

  function applyMode() {
    if (fallbackMode()) {
      doc.documentElement.classList.remove("dq-smooth-caret-on");
      hideCaret();
    } else {
      doc.documentElement.classList.add("dq-smooth-caret-on");
      schedule();
    }
  }
  applyMode();

  // ---------- 事件监听 ----------
  var events = [
    "focusin", "focusout", "input", "keydown", "keyup", "mouseup", "click", "select",
    "selectionchange", "compositionstart", "compositionupdate", "compositionend"
  ];
  for (var i = 0; i < events.length; i++) {
    doc.addEventListener(events[i], schedule, true);
  }
  doc.addEventListener("compositionstart", function () { state.composing = true; schedule(); }, true);
  doc.addEventListener("compositionupdate", function () { state.composing = true; schedule(); }, true);
  doc.addEventListener("compositionend", function () { state.composing = false; schedule(); setTimeout(schedule, 0); }, true);
  doc.addEventListener("focusout", function () { state.composing = false; }, true);
  doc.addEventListener("scroll", schedule, true);
  win.addEventListener("scroll", schedule, true);
  win.addEventListener("resize", schedule, true);
  win.addEventListener("blur", hideCaret);
  win.addEventListener("focus", schedule);

  function onMediaChange() { applyMode(); }
  if (motionQuery) {
    if (motionQuery.addEventListener) motionQuery.addEventListener("change", onMediaChange);
    else if (motionQuery.addListener) motionQuery.addListener(onMediaChange);
  }
  if (forcedQuery) {
    if (forcedQuery.addEventListener) forcedQuery.addEventListener("change", onMediaChange);
    else if (forcedQuery.addListener) forcedQuery.addListener(onMediaChange);
  }

  if (win.MutationObserver) {
    new win.MutationObserver(function (records) {
      // Measuring text changes the mirror itself. React only to page changes,
      // otherwise each frame schedules another frame even while typing is idle.
      if (records.some(function (record) {
        return !mirror.contains(record.target) && !caret.contains(record.target);
      })) schedule();
    }).observe(doc.body, { childList: true, subtree: true });
  }
})();
</script>
</body></html>"""
