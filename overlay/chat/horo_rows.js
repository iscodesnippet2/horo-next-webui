// Long transcripts: the browser skips layout and paint of messages far off screen.
//
// Upstream rebuilds every row on each render, then reads scroll geometry, so each
// render lays the whole transcript out. Its own ways around that are off on a
// desktop: a windowed transcript flickered when scrolled up, and
// content-visibility made the view jump, because an estimated height stood in
// for a row's real one. Here a row is skipped only at the height it really had:
// one never measured is laid out as before, so the scroll height does not move.
//
// A row whose content comes after the render (a diagram, an image, a loaded file)
// is short until then, and filling in above the view pushed the reader away. Such
// a row keeps the height it had until its content is back.
//
// ui.js calls _horoRememberRows before it wipes the rows and _horoSkipRows once
// it has built them (horo_overlay.py).
(function(){
  const MIN_ROWS = 40;      // Below this a full layout is cheap.
  const KEEP_LAST = 4;      // The tail is on screen, or being written.
  const MARGIN = '1000px';  // Rendered for real well before it scrolls into view.
  const MAX_HEIGHTS = 4000;
  const HOLD_MS = 4000;     // By then what a row loads is in, or is not coming.
  // Their height settles after the render, or their loaders look at the layout.
  const UNSETTLED = 'img,video,audio,iframe,canvas,embed,object,textarea,.mermaid-block,[class*="-load"]';
  const DISCLOSED = 'details[open],.tool-call-group:not(.tool-call-group-collapsed),.open';

  const heights = new Map();  // What a row shows, at the current width -> its height.
  const state = new WeakMap(); // row -> {key, open}, as built.
  let width = 0, seen = null, held = [], holding = 0;

  // Touch browsers keep upstream's own rules: their momentum scrolling is its own problem.
  const usable = () => window.CSS && CSS.supports('content-visibility', 'auto') && window.IntersectionObserver
    && !matchMedia('(pointer: coarse)').matches;

  // Both taken when the row was just built, so the same message gives the same key.
  function keyOf(row){
    const text = row.textContent;
    let hash = 5381;
    for (let i = 0; i < text.length; i++) hash = (hash * 33 ^ text.charCodeAt(i)) | 0;
    return `${text.length}:${hash}:${row.childElementCount}:${row.className}`;
  }
  const opened = row => row.querySelectorAll(DISCLOSED).length;

  function skip(row, height){
    row.style.containIntrinsicHeight = `${height}px`;
    row.style.contentVisibility = 'auto';
  }
  function show(row){
    row.style.contentVisibility = '';
    row.style.containIntrinsicHeight = '';
  }
  const skipped = row => row.style.contentVisibility === 'auto';
  function remember(row, height){
    const built = state.get(row);
    // Opened or folded since: its height is not that of the row as built.
    if (built && height > padding && opened(row) === built.open) heights.set(built.key, height - padding);
  }
  // contain-intrinsic-height is the content box; upstream's rows pad top and bottom.
  let padding = 0, borderBox = true;

  function release(){
    clearTimeout(holding);
    for (const row of held) row.style.minHeight = '';
    held = [];
  }
  function hold(rows){
    release();
    for (const row of rows) {
      const height = heights.get(state.get(row).key);
      if (!height) continue;
      row.style.minHeight = `${height + (borderBox ? padding : 0)}px`;
      held.push(row);
    }
    if (held.length) holding = setTimeout(release, HOLD_MS);
  }

  function forget(){
    heights.clear();
    release();
    const inner = $('msgInner');
    if (inner) for (const row of inner.children) if (skipped(row)) show(row);
  }

  window._horoRememberRows = function(inner){
    if (!usable()) return;
    if (heights.size > MAX_HEIGHTS) heights.clear();
    // Read here, where the layout is current: after the rebuild it would force one.
    const first = inner.querySelector('.msg-row');
    if (!first) return;
    const style = getComputedStyle(first);
    padding = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
    borderBox = style.boxSizing === 'border-box';
    for (const row of inner.children) {
      // A skipped row's was remembered when it was skipped.
      if (state.has(row) && !skipped(row)) remember(row, row.getBoundingClientRect().height);
    }
  };

  window._horoSkipRows = function(inner){
    if (seen) { seen.disconnect(); seen = null; }
    if (!usable()) return;
    const built = [...inner.children].filter(row => row.classList.contains('msg-row') && row.id !== 'liveAssistantTurn');
    for (const row of built) state.set(row, {key: keyOf(row), open: opened(row)});
    hold(built.filter(row => row.querySelector(UNSETTLED)));
    if (built.length < MIN_ROWS) return;
    const rows = built.slice(0, -KEEP_LAST).filter(row => !row.querySelector(UNSETTLED));
    for (const row of rows) {
      const height = heights.get(state.get(row).key);
      if (height) skip(row, height);
    }
    // Near the view a row is an ordinary one, whose menus may reach outside it.
    // Leaving, it is skipped at the height it has right then.
    seen = new IntersectionObserver(entries => {
      for (const {target, isIntersecting, boundingClientRect} of entries) {
        if (isIntersecting) { if (skipped(target)) show(target); }
        else if (!skipped(target) && boundingClientRect.height > padding && !target.querySelector(UNSETTLED)) {
          skip(target, boundingClientRect.height - padding);
          remember(target, boundingClientRect.height);
        }
      }
    }, {root: $('messages'), rootMargin: `${MARGIN} 0px`});
    for (const row of rows) seen.observe(row);
  };

  // A new width or font size gives every row a new height: measure afresh.
  document.addEventListener('DOMContentLoaded', () => {
    const inner = $('msgInner');
    if (!inner || !window.ResizeObserver) return;
    new ResizeObserver(() => {
      if (inner.clientWidth === width) return;
      width = inner.clientWidth;
      forget();
    }).observe(inner);
    new MutationObserver(forget).observe(document.documentElement, {attributes: true});
  });
})();
