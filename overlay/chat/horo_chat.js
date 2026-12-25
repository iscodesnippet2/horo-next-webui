// horo-next-webui: two chat-view aids, hung on upstream's composer and transcript.
//
// 1. Composer expand: a button at the composer's top right switches the message
//    box between upstream's auto-sized height and a tall fixed one. While tall,
//    a stylesheet rule with !important outranks the inline height autoResize()
//    writes, so nothing shrinks it; switching back clears that and hands the
//    height to autoResize() again.
// 2. Message rail: a vertical rail beside the transcript, one tick per message a
//    person sent. Hover or focus shows the start of the message; the current
//    one is marked; a click (or Enter) jumps there through upstream's own
//    jumpToTurnQuestion(), which also reaches rows the virtualized transcript
//    or the render window has not mounted. Ticks are spaced by order, not by
//    pixel position, so unmounted rows have a place too; when they would be
//    closer than RAIL_MIN_GAP px only a sample is drawn, and the pointer still
//    picks the nearest message. A truncated history shows a button that loads
//    the rest. Hidden at 640px and below; thinner up to 900px.
'use strict';

(function () {
  const ROOT = typeof window !== 'undefined' ? window : globalThis;
  const RAIL_MIN_GAP = 6;       // px between drawn ticks
  const PREVIEW_CHARS = 80;
  const PAGE_STEP = 0.1;        // PageUp/PageDown move this share of the messages

  // ── Pure helpers (overlay/tests/test_chat.py runs these in node) ──────────
  // Which of n ticks to draw on a rail `height` px tall: all of them, or one
  // per bucket when they would be closer than minGap. Always includes the last.
  function tickSample(n, height, minGap) {
    n = Math.max(0, Math.floor(Number(n) || 0));
    if (!n) return [];
    const cap = Math.max(1, Math.floor((Number(height) || 0) / Math.max(1, Number(minGap) || 1)));
    if (n <= cap) return Array.from({ length: n }, (_, i) => i);
    const out = [];
    for (let b = 0; b < cap; b++) {
      const i = Math.min(n - 1, Math.floor(((b + 0.5) * n) / cap));
      if (out[out.length - 1] !== i) out.push(i);
    }
    if (out[out.length - 1] !== n - 1) out[out.length - 1] = n - 1;
    return out;
  }
  // Where tick i of n sits on the rail, as a fraction of its height.
  function tickFraction(i, n) {
    return n > 0 ? (i + 0.5) / n : 0;
  }
  // The message under a pointer `y` px from the rail's top.
  function indexAt(y, height, n) {
    if (!(n > 0) || !(height > 0)) return -1;
    return Math.max(0, Math.min(n - 1, Math.floor((y / height) * n)));
  }
  // The current message: the last one whose row starts above the reading line
  // (`aboveRaw`, the largest such rawIdx, or null), else the last one before
  // the first mounted row (`firstMountedRaw`) — the virtualized rows above the
  // viewport. rawIdxs ascend. Returns an index into rawIdxs, or -1.
  function currentIndex(rawIdxs, aboveRaw, firstMountedRaw) {
    const limit = aboveRaw != null ? aboveRaw : (firstMountedRaw != null ? firstMountedRaw - 1 : null);
    if (limit == null) return -1;
    let lo = 0, hi = rawIdxs.length - 1, found = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (rawIdxs[mid] <= limit) { found = mid; lo = mid + 1; } else hi = mid - 1;
    }
    return found;
  }
  // The last of n rows whose top is at or above `line`, or -1. `topOf(i)` ascends;
  // null for a row that is not displayed.
  function lastAbove(n, topOf, line) {
    let lo = 0, hi = n - 1, found = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      let i = mid, top = topOf(i);
      while (top == null && i > lo) top = topOf(--i);
      if (top == null) lo = mid + 1;
      else if (top <= line) { found = i; lo = mid + 1; }
      else hi = i - 1;
    }
    return found;
  }
  // The start of a message, on one line.
  function excerpt(text, max) {
    const s = String(text || '').replace(/\s+/g, ' ').trim();
    return s.length > max ? s.slice(0, max).trimEnd() + '…' : s;
  }

  ROOT.HoroChat = { tickSample, tickFraction, indexAt, currentIndex, lastAbove, excerpt, RAIL_MIN_GAP };
  if (typeof document === 'undefined') return;

  const $id = (id) => document.getElementById(id);
  const ICON_EXPAND = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
    + 'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 3h6v6"/><path d="M9 21H3v-6"/>'
    + '<path d="M21 3l-7 7"/><path d="M3 21l7-7"/></svg>';
  const ICON_COLLAPSE = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
    + 'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 14h6v6"/><path d="M20 10h-6V4"/>'
    + '<path d="M14 10l7-7"/><path d="M3 21l7-7"/></svg>';

  // ── 1. Composer expand ─────────────────────────────────────────────────────
  const composer = { box: null, ta: null, btn: null, expanded: false };

  function placeExpandButton() {
    const { box, ta, btn } = composer;
    if (!box || !ta || !btn) return;
    // The attachment tray and voice bars sit above the textarea inside the box.
    btn.style.top = Math.max(4, ta.offsetTop + 6) + 'px';
  }

  function setComposerExpanded(on) {
    const { box, ta, btn } = composer;
    if (!box || !ta || !btn) return;
    composer.expanded = !!on;
    box.classList.toggle('horo-composer-expanded', composer.expanded);
    const label = composer.expanded ? '還原輸入框高度' : '放大輸入框';
    btn.setAttribute('aria-expanded', String(composer.expanded));
    btn.setAttribute('aria-label', label);
    btn.title = label;
    btn.innerHTML = composer.expanded ? ICON_COLLAPSE : ICON_EXPAND;
    // Expanded: the !important rule owns the height. Collapsed: autoResize does.
    ta.style.height = '';
    if (!composer.expanded && typeof ROOT.autoResize === 'function') {
      try { ROOT.autoResize(); } catch (_) {}
    }
    placeExpandButton();
    if (typeof ROOT._repinMessagesAfterComposerResize === 'function') {
      try { ROOT._repinMessagesAfterComposerResize(); } catch (_) {}
    }
  }

  function initComposerExpand() {
    const box = $id('composerBox'), ta = $id('msg');
    if (!box || !ta || $id('horoComposerExpand')) return;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.id = 'horoComposerExpand';
    btn.className = 'horo-composer-expand';
    btn.setAttribute('aria-controls', 'msg');
    box.insertBefore(btn, ta);
    box.classList.add('horo-has-expand');
    Object.assign(composer, { box, ta, btn });
    btn.addEventListener('click', () => setComposerExpanded(!composer.expanded));
    // Alt+Shift+E from the composer toggles too, keeping the caret where it is.
    ta.addEventListener('keydown', (e) => {
      if (e.altKey && e.shiftKey && !e.ctrlKey && !e.metaKey && (e.code === 'KeyE' || e.key === 'E' || e.key === 'e')) {
        e.preventDefault();
        setComposerExpanded(!composer.expanded);
      }
    });
    setComposerExpanded(false);
    if (typeof ResizeObserver !== 'undefined') new ResizeObserver(placeExpandButton).observe(box);
  }

  // ── 2. Message rail ────────────────────────────────────────────────────────
  const rail = {
    wrap: null, el: null, track: null, ticks: null, current: null, cursor: null, tip: null, more: null,
    entries: [],      // rawIdx of each user message, ascending
    key: '', currentIdx: -1, cursorIdx: -1, focused: false, hovering: false, raf: null,
  };

  // Upstream's `S` and `_messagesTruncated` are top-level const/let: global, but not on window.
  function state() {
    try { return typeof S !== 'undefined' ? S : null; } catch (_) { return null; }
  }
  function sid() { const s = state(); return (s && s.session && s.session.session_id) || null; }
  function busy() { const s = state(); return !!(s && (s.busy || s.activeStreamId)); }
  function truncated() {
    try { return typeof _messagesTruncated !== 'undefined' && !!_messagesTruncated; } catch (_) { return false; }
  }

  function userEntries() {
    const s = state();
    const msgs = (s && s.messages) || [];
    let vis = null;
    if (typeof ROOT._getVisibleMessagesWithIdx === 'function') {
      try { vis = ROOT._getVisibleMessagesWithIdx(); } catch (_) { vis = null; }
    }
    if (!Array.isArray(vis)) vis = msgs.map((m, rawIdx) => ({ m, rawIdx }));
    const out = [];
    for (const e of vis) {
      const m = e && e.m;
      if (m && m.role === 'user' && m._source !== 'process_wakeup' && m._source !== 'delegation_wakeup') out.push(e.rawIdx);
    }
    return out;
  }

  function previewFor(rawIdx) {
    const s = state();
    const m = s && s.messages && s.messages[rawIdx];
    if (!m) return '';
    let text = typeof ROOT.msgContent === 'function' ? ROOT.msgContent(m) : String(m.content || '');
    try {
      if (typeof ROOT._stripWorkspaceDisplayPrefix === 'function') text = ROOT._stripWorkspaceDisplayPrefix(text);
      if (typeof ROOT._stripAttachedFilesMarkerForDisplay === 'function') text = ROOT._stripAttachedFilesMarkerForDisplay(text);
    } catch (_) {}
    text = excerpt(text, PREVIEW_CHARS);
    if (!text && m.attachments && m.attachments.length) text = '（附件）';
    return text || '（空白訊息）';
  }

  function buildRail() {
    const shell = document.querySelector('#mainChat .messages-shell');
    if (!shell || $id('horoMsgRail')) return;
    const wrap = document.createElement('div');
    wrap.className = 'horo-msg-rail-wrap';
    wrap.hidden = true;
    wrap.innerHTML =
      '<button type="button" class="horo-msg-rail-more" id="horoMsgRailMore" hidden '
      + 'aria-label="載入更早的訊息" title="載入更早的訊息">'
      + '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" '
      + 'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="18 15 12 9 6 15"/></svg></button>'
      + '<div class="horo-msg-rail" id="horoMsgRail" role="slider" tabindex="0" aria-orientation="vertical" '
      + 'aria-label="使用者訊息刻度" aria-describedby="horoMsgRailHelp" aria-valuemin="1">'
      + '<div class="horo-msg-rail-track"><div class="horo-msg-rail-ticks"></div>'
      + '<span class="horo-msg-rail-current" aria-hidden="true"></span>'
      + '<span class="horo-msg-rail-cursor" aria-hidden="true"></span></div></div>'
      + '<span class="sr-only" id="horoMsgRailHelp">上下鍵選擇訊息，Enter 跳到該訊息</span>'
      + '<div class="horo-msg-rail-tip" id="horoMsgRailTip" role="tooltip" hidden></div>';
    shell.appendChild(wrap);
    Object.assign(rail, {
      wrap,
      el: wrap.querySelector('.horo-msg-rail'),
      track: wrap.querySelector('.horo-msg-rail-track'),
      ticks: wrap.querySelector('.horo-msg-rail-ticks'),
      current: wrap.querySelector('.horo-msg-rail-current'),
      cursor: wrap.querySelector('.horo-msg-rail-cursor'),
      tip: wrap.querySelector('.horo-msg-rail-tip'),
      more: wrap.querySelector('.horo-msg-rail-more'),
    });
    rail.el.addEventListener('pointermove', (e) => {
      rail.hovering = true;
      showCursor(indexAt(e.clientY - rail.track.getBoundingClientRect().top, rail.track.clientHeight, rail.entries.length));
    });
    rail.el.addEventListener('pointerleave', () => {
      rail.hovering = false;
      if (rail.focused) showCursor(rail.cursorIdx); else hideCursor();
    });
    rail.el.addEventListener('click', (e) => {
      const i = indexAt(e.clientY - rail.track.getBoundingClientRect().top, rail.track.clientHeight, rail.entries.length);
      if (i >= 0) jumpTo(i);
    });
    // A pointer press focuses the slider; the tip is already following the pointer.
    rail.el.addEventListener('focus', () => {
      rail.focused = true;
      if (!rail.hovering) showCursor(rail.currentIdx >= 0 ? rail.currentIdx : rail.entries.length - 1);
    });
    rail.el.addEventListener('blur', () => {
      rail.focused = false;
      if (!rail.hovering) hideCursor();
    });
    rail.el.addEventListener('keydown', onRailKey);
    rail.more.addEventListener('click', loadEarlier);
    if (typeof ResizeObserver !== 'undefined') new ResizeObserver(() => layoutTicks()).observe(rail.track);
  }

  function onRailKey(e) {
    const n = rail.entries.length;
    if (!n) return;
    const at = rail.cursorIdx >= 0 ? rail.cursorIdx : Math.max(0, rail.currentIdx);
    const step = Math.max(1, Math.round(n * PAGE_STEP));
    let next = null;
    switch (e.key) {
      case 'ArrowUp': case 'ArrowLeft': next = at - 1; break;
      case 'ArrowDown': case 'ArrowRight': next = at + 1; break;
      case 'PageUp': next = at - step; break;
      case 'PageDown': next = at + step; break;
      case 'Home': next = 0; break;
      case 'End': next = n - 1; break;
      case 'Enter': case ' ': e.preventDefault(); jumpTo(at); return;
      case 'Escape': hideCursor(); rail.el.blur(); return;
      default: return;
    }
    e.preventDefault();
    showCursor(Math.max(0, Math.min(n - 1, next)));
  }

  function showCursor(i) {
    const n = rail.entries.length;
    if (i < 0 || i >= n) { hideCursor(); return; }
    rail.cursorIdx = i;
    const top = tickFraction(i, n) * 100 + '%';
    rail.cursor.style.top = top;
    rail.cursor.classList.add('is-on');
    const preview = previewFor(rail.entries[i]);
    rail.tip.innerHTML = '';
    const num = document.createElement('span');
    num.className = 'horo-msg-rail-tip-num';
    num.textContent = (i + 1) + ' / ' + n;
    const body = document.createElement('span');
    body.className = 'horo-msg-rail-tip-text';
    body.textContent = preview;
    rail.tip.append(num, body);
    if (i === rail.currentIdx) {
      const here = document.createElement('span');
      here.className = 'horo-msg-rail-tip-here';
      here.textContent = '目前段落';
      rail.tip.append(here);
    }
    rail.tip.hidden = false;
    // The tip's middle on the tick, kept inside the rail's column.
    const trackTop = rail.track.offsetTop;
    const y = trackTop + tickFraction(i, n) * rail.track.clientHeight;
    const h = rail.tip.offsetHeight;
    const maxTop = Math.max(0, rail.wrap.clientHeight - h);
    rail.tip.style.top = Math.max(0, Math.min(maxTop, y - h / 2)) + 'px';
    rail.el.setAttribute('aria-valuemax', String(n));
    rail.el.setAttribute('aria-valuenow', String(i + 1));
    rail.el.setAttribute('aria-valuetext', '第 ' + (i + 1) + ' 則，共 ' + n + ' 則：' + preview);
  }

  function hideCursor() {
    rail.cursorIdx = -1;
    if (!rail.cursor) return;
    rail.cursor.classList.remove('is-on');
    rail.tip.hidden = true;
    syncAria();
  }

  function syncAria() {
    const n = rail.entries.length;
    if (!rail.el) return;
    rail.el.setAttribute('aria-valuemax', String(Math.max(1, n)));
    if (rail.cursorIdx >= 0) return;  // showCursor() owns the value while a message is previewed
    const i = rail.currentIdx >= 0 ? rail.currentIdx : 0;
    rail.el.setAttribute('aria-valuenow', String(Math.min(n, i + 1) || 1));
    rail.el.setAttribute('aria-valuetext', n ? ('第 ' + (i + 1) + ' 則，共 ' + n + ' 則') : '沒有訊息');
  }

  function layoutTicks() {
    if (!rail.ticks) return;
    const n = rail.entries.length;
    const h = rail.track.clientHeight;
    const drawn = tickSample(n, h, RAIL_MIN_GAP);
    rail.wrap.classList.toggle('is-dense', drawn.length < n);
    const frag = document.createDocumentFragment();
    for (const i of drawn) {
      const t = document.createElement('span');
      t.className = 'horo-msg-tick';
      t.style.top = tickFraction(i, n) * 100 + '%';
      t.dataset.i = String(i);
      frag.append(t);
    }
    rail.ticks.replaceChildren(frag);
    placeCurrent();
    if (rail.cursorIdx >= 0) showCursor(Math.min(rail.cursorIdx, n - 1));
  }

  function placeCurrent() {
    const n = rail.entries.length;
    if (!rail.current) return;
    rail.current.classList.toggle('is-on', rail.currentIdx >= 0);
    if (rail.currentIdx >= 0) rail.current.style.top = tickFraction(rail.currentIdx, n) * 100 + '%';
    syncAria();
  }

  // Upstream's workspace-panel edge handle (fixed, mid-height on the right, wide
  // screens with the panel closed) would cover the rail: give the rail the
  // longer of the stretches above or below it.
  function avoidEdgeToggle() {
    const wrap = rail.wrap;
    if (!wrap || wrap.hidden) return;
    wrap.style.top = '';
    wrap.style.bottom = '';
    const handle = document.querySelector('.workspace-panel-edge-toggle');
    if (!handle || !handle.getClientRects().length || getComputedStyle(handle).pointerEvents === 'none') return;
    const h = handle.getBoundingClientRect(), w = wrap.getBoundingClientRect();
    if (h.right <= w.left || h.left >= w.right || h.bottom <= w.top || h.top >= w.bottom) return;
    const parent = wrap.offsetParent ? wrap.offsetParent.getBoundingClientRect() : { top: 0, bottom: window.innerHeight };
    const gap = 8, above = h.top - gap - w.top, below = w.bottom - (h.bottom + gap);
    if (above >= below) wrap.style.bottom = (parent.bottom - (h.top - gap)) + 'px';
    else wrap.style.top = (h.bottom + gap - parent.top) + 'px';
  }

  // Rebuild only what changed: the tick list when the user messages changed,
  // the current mark on every call.
  function syncRail() {
    rail.raf = null;
    buildRail();
    if (!rail.wrap) return;
    const id = sid();
    const entries = id ? userEntries() : [];
    const isTruncated = !!id && truncated();
    const show = entries.length >= 2 || (isTruncated && entries.length >= 1);
    rail.wrap.hidden = !show;
    rail.more.hidden = !isTruncated;
    rail.more.disabled = busy();
    if (show) avoidEdgeToggle();
    const key = (id || '') + '|' + entries.join(',');
    if (key !== rail.key) {
      if (id !== rail.key.split('|', 1)[0]) { rail.cursorIdx = -1; if (rail.tip) rail.tip.hidden = true; }
      rail.key = key;
      rail.entries = entries;
      if (show) layoutTicks();
    }
    updateCurrent();
  }

  // Next frame, or soon if frames are not running (a background tab).
  function scheduleSync() {
    if (rail.raf) return;
    const run = () => {
      if (!rail.raf) return;
      cancelAnimationFrame(rail.raf.frame);
      clearTimeout(rail.raf.timer);
      syncRail();
    };
    rail.raf = { frame: requestAnimationFrame(run), timer: setTimeout(run, 120) };
  }

  function rowRaw(row) {
    const fallback = Number(row.dataset.msgIdx);
    if (typeof ROOT._rowCurrentRawIdx === 'function') {
      try { return ROOT._rowCurrentRawIdx(row, fallback); } catch (_) {}
    }
    return fallback;
  }

  function updateCurrent() {
    const box = $id('messages');
    if (!box || !rail.wrap || rail.wrap.hidden) return;
    const top = box.getBoundingClientRect().top;
    const line = top + Math.min(120, box.clientHeight * 0.3);
    // Only a person's messages have ticks, and those are rows of their own: halve
    // the way to the last one above the line. Asking every message inside every
    // row, as this once did, laid out the whole transcript on each scroll.
    const rows = box.querySelectorAll('#msgInner > [data-msg-idx]');
    const at = lastAbove(rows.length, (i) => (rows[i].getClientRects().length ? rows[i].getBoundingClientRect().top : null), line);
    const rawOf = (row) => { const raw = row ? rowRaw(row) : NaN; return Number.isFinite(raw) ? raw : null; };
    let aboveRaw = rawOf(rows[at]);
    const firstMountedRaw = rawOf(box.querySelector('#msgInner [data-msg-idx]'));
    // The bottom of the transcript: the last message is the current one.
    if (box.scrollHeight - box.scrollTop - box.clientHeight < 4 && rail.entries.length) {
      aboveRaw = Math.max(aboveRaw == null ? -1 : aboveRaw, rail.entries[rail.entries.length - 1]);
    }
    const i = currentIndex(rail.entries, aboveRaw, firstMountedRaw);
    if (i !== rail.currentIdx) {
      rail.currentIdx = i;
      placeCurrent();
    }
  }

  function jumpTo(i) {
    const raw = rail.entries[i];
    if (raw == null) return;
    rail.currentIdx = i;
    placeCurrent();
    if (typeof ROOT.jumpToTurnQuestion === 'function') ROOT.jumpToTurnQuestion(raw, -1);
  }

  async function loadEarlier() {
    if (busy() || typeof ROOT._ensureAllMessagesLoaded !== 'function') return;
    const id = sid();
    rail.more.disabled = true;
    try {
      await ROOT._ensureAllMessagesLoaded();
      if (sid() !== id) return;
      // Older rows exist now; re-render so every row's index is current.
      if (typeof ROOT.renderMessages === 'function') ROOT.renderMessages({ preserveScroll: true });
    } catch (_) {
    } finally {
      scheduleSync();
    }
  }

  function initRail() {
    buildRail();
    const box = $id('messages'), inner = $id('msgInner');
    if (box) box.addEventListener('scroll', scheduleSync, { passive: true });
    if (inner && typeof MutationObserver !== 'undefined') new MutationObserver(scheduleSync).observe(inner, { childList: true });
    window.addEventListener('resize', scheduleSync);
    // The handle comes and goes with the workspace panel.
    if (typeof MutationObserver !== 'undefined') {
      new MutationObserver(scheduleSync).observe(document.documentElement, { attributes: true, attributeFilter: ['data-workspace-panel'] });
    }
    // Every transcript repaint — a send, a session switch, a reload — goes through renderMessages.
    const orig = ROOT.renderMessages;
    if (typeof orig === 'function' && !orig._horoRail) {
      const wrapped = function () {
        const result = orig.apply(this, arguments);
        scheduleSync();
        return result;
      };
      wrapped._horoRail = true;
      ROOT.renderMessages = wrapped;
    }
    scheduleSync();
  }

  function init() {
    initComposerExpand();
    initRail();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
  else init();
})();
