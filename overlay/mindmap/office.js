// Kanban office, the mind map's right-hand panel: each kanban worker is a pixel
// character with a desk. Busy ones type, quiet ones sit still, blocked ones turn
// round and raise a "!", idle ones wander the lounge. Reads /api/kanban/workers;
// a list under the picture says the same in words. Art: office-sprites.png,
// made by overlay/office/make_sprites.py from Pixel Agents (MIT).
const OFFICE_ATLAS = {w: 288, h: 416, src: 'static/office-sprites.png'};
// Character i's sheet is at ((i % 2) * 128, floor(i / 2) * 96): rows down, up,
// right; frames walk 0-2, type 3-4, read 5-6, seated 7; each 16x32.
const OFFICE_CAST = 8;
const OFFICE_ROW = {down: 0, up: 1, right: 2};
const OFFICE_ITEM = {
  desk: [0, 384, 48, 32], pcOff: [48, 384, 16, 32], pcOn: [[64, 384, 16, 32], [80, 384, 16, 32], [96, 384, 16, 32]],
  chair: [112, 384, 16, 32], sofa: [128, 400, 32, 16], plant: [160, 384, 16, 32], table: [176, 384, 32, 32],
  board: [208, 384, 32, 32], shelf: [240, 400, 32, 16], clock: [272, 384, 16, 32],
};
const OFFICE_W = 160;          // logical pixels; drawn at a whole or half multiple
const OFFICE_DESK_ROW = 72;
const OFFICE_TOP = 36;
const OFFICE_LOUNGE = 64;
const OFFICE_POLL_MS = 10000;
const OFFICE_SPEED = 36;       // logical pixels a second
const OFFICE_STATE = {
  busy: {label: '忙碌', color: '#1d4ed8'},
  quiet: {label: '沒有動靜', color: '#b45309'},
  blocked: {label: '卡住', color: '#b91c1c'},
  idle: {label: '閒置', color: '#64748b'},
};

const office = {
  mounted: false, active: false, timer: null, frame: 0, last: 0, inFlight: false,
  data: null, error: '', hidden: false, actors: new Map(), atlas: null, ready: false, hover: null,
  still: false,
};

function _officeHiddenByTabs() {
  return typeof _getHiddenTabs === 'function' && _getHiddenTabs().includes('kanban');
}

function _officeSprite(name) {
  let h = 0;
  for (const ch of name) h = (h * 31 + ch.codePointAt(0)) >>> 0;
  return h % OFFICE_CAST;
}

function _officeDesk(i) {
  const col = i % 3, row = Math.floor(i / 3);
  const x = 4 + col * 52, y = OFFICE_TOP + row * OFFICE_DESK_ROW;
  return {x, y, seat: {x: x + 16, y: y + 26}, front: {x: x + 16, y: y + 30}};
}

function _officeLoungeTop(count) {
  return OFFICE_TOP + Math.ceil(Math.max(count, 1) / 3) * OFFICE_DESK_ROW;
}

// A free spot in the lounge: of a few random ones, the farthest from everyone else.
function _officeLoungeSpot(count, self) {
  const top = _officeLoungeTop(count);
  const others = [...office.actors.values()].filter(a => a !== self).map(a => a.target || a);
  let best = null, room = -1;
  for (let i = 0; i < 8; i++) {
    const spot = {x: 22 + Math.random() * (OFFICE_W - 92), y: top + 2 + Math.random() * 20};
    const near = Math.min(Infinity, ...others.map(o => Math.hypot(o.x - spot.x, (o.y - spot.y) * 1.5)));
    if (near > room) { best = spot; room = near; }
  }
  return best;
}

// Where a worker belongs for its state, and how it stands there.
function _officeGoal(w, i) {
  const desk = _officeDesk(i);
  if (w.state === 'busy') return {...desk.seat, row: 'up', pose: 'type'};
  if (w.state === 'quiet') return {...desk.seat, row: 'up', pose: 'sit'};
  if (w.state === 'blocked') return {...desk.front, row: 'down', pose: 'stand'};
  return null; // idle: the lounge, somewhere new now and then
}

function _officeSync() {
  const workers = office.data ? office.data.workers : [];
  const seen = new Set();
  workers.forEach((w, i) => {
    seen.add(w.name);
    const goal = _officeGoal(w, i);
    let a = office.actors.get(w.name);
    if (!a) {
      // Someone new starts where they belong; only a change of state walks.
      const spot = goal || _officeLoungeSpot(workers.length);
      a = {name: w.name, sprite: _officeSprite(w.name), x: spot.x, y: spot.y, target: null, row: 'down',
           flip: false, pose: 'stand', rest: 0};
      office.actors.set(w.name, a);
    }
    a.worker = w;
    if (goal) {
      a.target = {x: goal.x, y: goal.y};
      a.goal = goal;
    } else if (a.goal || a.y < _officeLoungeTop(workers.length)) {
      // Back to the lounge, which moves down when a row of desks is added.
      a.goal = null;
      a.target = _officeLoungeSpot(workers.length, a);
    }
    if (office.still && a.target) { a.x = a.target.x; a.y = a.target.y; }
  });
  for (const name of [...office.actors.keys()]) if (!seen.has(name)) office.actors.delete(name);
}

function _officeStep(dt, now) {
  const count = office.data ? office.data.workers.length : 0;
  for (const a of office.actors.values()) {
    if (a.target) {
      // Across first, then up or down: people walk the aisles, not through desks.
      const dx = a.target.x - a.x, dy = a.target.y - a.y;
      const step = OFFICE_SPEED * dt;
      if (Math.abs(dx) > 0.5) {
        a.x += Math.sign(dx) * Math.min(step, Math.abs(dx));
        a.row = 'right';
        a.flip = dx < 0;
        a.pose = 'walk';
        continue;
      }
      if (Math.abs(dy) > 0.5) {
        a.y += Math.sign(dy) * Math.min(step, Math.abs(dy));
        a.row = dy < 0 ? 'up' : 'down';
        a.flip = false;
        a.pose = 'walk';
        continue;
      }
      a.x = a.target.x;
      a.y = a.target.y;
      a.target = null;
      a.rest = now + 3000 + Math.random() * 6000;
    }
    if (a.goal) {
      a.row = a.goal.row;
      a.pose = a.goal.pose;
      a.flip = false;
    } else {
      a.row = 'down';
      a.flip = false;
      a.pose = 'stand';
      if (!office.still && now > a.rest) a.target = _officeLoungeSpot(count, a);
    }
  }
}

function _officeFrame(a, now) {
  const tick = office.still ? 0 : now;
  if (a.pose === 'walk') return [0, 1, 2, 1][Math.floor(tick / 150) % 4];
  if (a.pose === 'type') return 3 + Math.floor(tick / 300) % 2;
  if (a.pose === 'sit') return 7;
  return 1;
}

function _officeBlit(ctx, rect, x, y, flip) {
  const [sx, sy, w, h] = rect;
  if (!flip) return ctx.drawImage(office.atlas, sx, sy, w, h, Math.round(x), Math.round(y), w, h);
  ctx.save();
  ctx.translate(Math.round(x) + w, Math.round(y));
  ctx.scale(-1, 1);
  ctx.drawImage(office.atlas, sx, sy, w, h, 0, 0, w, h);
  ctx.restore();
}

function _officeCharRect(a, frame) {
  const ox = (a.sprite % 2) * 128, oy = Math.floor(a.sprite / 2) * 96;
  return [ox + frame * 16, oy + OFFICE_ROW[a.row] * 32, 16, 32];
}

function _officeHeight(count) {
  return _officeLoungeTop(count) + OFFICE_LOUNGE;
}

function _officeDraw(now) {
  const canvas = $('mmOfficeCanvas');
  if (!canvas || !office.ready || !office.data) return;
  const workers = office.data.workers;
  const h = _officeHeight(workers.length);
  const panel = canvas.parentElement, style = getComputedStyle(panel);
  const box = panel.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) || OFFICE_W * 2;
  // Whole or half steps: a narrow panel still gets more than the smallest size.
  const scale = Math.max(1, Math.floor(box / OFFICE_W * 2) / 2);
  const dpr = window.devicePixelRatio || 1;
  canvas.style.width = `${OFFICE_W * scale}px`;
  canvas.style.height = `${h * scale}px`;
  const pw = Math.round(OFFICE_W * scale * dpr), ph = Math.round(h * scale * dpr);
  if (canvas.width !== pw || canvas.height !== ph) { canvas.width = pw; canvas.height = ph; }
  const scene = office.scene || (office.scene = document.createElement('canvas'));
  if (scene.width !== OFFICE_W || scene.height !== h) { scene.width = OFFICE_W; scene.height = h; }
  const ctx = scene.getContext('2d');
  ctx.imageSmoothingEnabled = false;
  // Wall, skirting, floorboards.
  ctx.fillStyle = '#2c3a57';
  ctx.fillRect(0, 0, OFFICE_W, 30);
  ctx.fillStyle = '#1e2840';
  ctx.fillRect(0, 28, OFFICE_W, 3);
  ctx.fillStyle = '#a8794c';
  ctx.fillRect(0, 31, OFFICE_W, h - 31);
  ctx.fillStyle = '#97693f';
  for (let y = 31; y < h; y += 8) ctx.fillRect(0, y, OFFICE_W, 1);
  for (let y = 31, k = 0; y < h; y += 8, k++) {
    for (let x = (k % 2) * 20; x < OFFICE_W; x += 40) ctx.fillRect(x, y, 1, 8);
  }
  _officeBlit(ctx, OFFICE_ITEM.board, 10, 0);
  _officeBlit(ctx, OFFICE_ITEM.shelf, 64, 14);
  _officeBlit(ctx, OFFICE_ITEM.clock, 136, -4);
  // Lounge.
  const lounge = _officeLoungeTop(workers.length);
  ctx.fillStyle = '#3d6b8c';
  ctx.fillRect(4, lounge + 6, OFFICE_W - 8, OFFICE_LOUNGE - 10);
  _officeBlit(ctx, OFFICE_ITEM.plant, 6, lounge + 4);
  _officeBlit(ctx, OFFICE_ITEM.sofa, OFFICE_W - 44, lounge + 8);
  _officeBlit(ctx, OFFICE_ITEM.table, OFFICE_W - 44, lounge + 22);
  // Desks, then everyone in order of their feet, so nearer ones stand in front.
  const pcTick = office.still ? 0 : Math.floor(now / 200) % 3;
  workers.forEach((w, i) => {
    const d = _officeDesk(i);
    const a = office.actors.get(w.name);
    const seated = a && a.goal && !a.target && a.goal.pose !== 'stand';
    _officeBlit(ctx, w.state === 'busy' ? OFFICE_ITEM.pcOn[pcTick] : w.state === 'idle' ? OFFICE_ITEM.pcOff
      : OFFICE_ITEM.pcOn[0], d.x + 16, d.y);
    _officeBlit(ctx, OFFICE_ITEM.desk, d.x, d.y + 14);
    if (!seated) _officeBlit(ctx, OFFICE_ITEM.chair, d.seat.x, d.seat.y + 2);
  });
  const actors = [...office.actors.values()].sort((p, q) => p.y - q.y);
  actors.forEach(a => _officeBlit(ctx, _officeCharRect(a, _officeFrame(a, now)), a.x, a.y, a.flip));
  // Up to scale, then the words, which stay sharp.
  const out = canvas.getContext('2d');
  out.imageSmoothingEnabled = false;
  out.setTransform(1, 0, 0, 1, 0, 0);
  out.drawImage(scene, 0, 0, pw, ph);
  const k = scale * dpr;
  out.font = `600 ${Math.round(10 * dpr)}px system-ui, sans-serif`;
  out.textAlign = 'center';
  out.textBaseline = 'top';
  actors.forEach(a => {
    const cx = (a.x + 8) * k, foot = (a.y + 32) * k + 2 * dpr;
    const label = a.name.length > 10 ? `${a.name.slice(0, 9)}…` : a.name;
    const width = out.measureText(label).width + 8 * dpr;
    out.fillStyle = 'rgba(15,23,42,.72)';
    out.fillRect(cx - width / 2, foot, width, 13 * dpr);
    out.fillStyle = '#fff';
    out.fillText(label, cx, foot + 1.5 * dpr);
    const mark = a.worker.state === 'blocked' ? '!' : a.worker.state === 'quiet' ? '…' : '';
    if (!mark || a.target) return;
    const by = (a.y - 2) * k, r = 8 * dpr;
    out.fillStyle = OFFICE_STATE[a.worker.state].color;
    out.beginPath();
    out.arc(cx, by, r, 0, Math.PI * 2);
    out.fill();
    out.fillStyle = '#fff';
    out.font = `700 ${Math.round(11 * dpr)}px system-ui, sans-serif`;
    out.textBaseline = 'middle';
    out.fillText(mark, cx, by + 0.5 * dpr);
    out.font = `600 ${Math.round(10 * dpr)}px system-ui, sans-serif`;
    out.textBaseline = 'top';
  });
}

function _officeLoop(now) {
  office.frame = 0;
  if (!office.active || document.hidden) return;
  const dt = office.last ? Math.min((now - office.last) / 1000, 0.25) : 0;
  office.last = now;
  _officeStep(dt, now);
  _officeDraw(now);
  // About twelve frames a second is all pixel art needs.
  if (!office.still) office.frame = setTimeout(() => requestAnimationFrame(_officeLoop), 80);
}

function _officeKick() {
  if (office.frame || !office.active) return;
  office.last = 0;
  office.frame = requestAnimationFrame(_officeLoop);
}

function _officeMinutes(seconds) {
  return Math.max(1, Math.round(seconds / 60));
}

function _officeLine(w) {
  const first = list => list[0] ? `：${list[0].title}${list.length > 1 || w.running_count > 1 ? ' 等' : ''}` : '';
  let text;
  if (w.state === 'busy') text = `忙碌${first(w.running)}`;
  else if (w.state === 'quiet') {
    text = `執行中，但 ${_officeMinutes(w.running[0].quiet_seconds || 0)} 分鐘沒有動靜：${w.running[0].title}`;
  } else if (w.state === 'blocked') text = `卡住 ${w.blocked_count} 張，需要處理：${w.blocked[0].title}`;
  else text = '閒置';
  if (w.queued_count) text += ` · 排隊 ${w.queued_count} 張`;
  return text;
}

function _officeRenderText() {
  const panel = $('mmOffice');
  const hide = office.hidden || _officeHiddenByTabs();
  panel.hidden = hide;
  if (hide) return;
  const error = $('mmOfficeError');
  error.hidden = !office.error;
  error.textContent = office.error;
  const canvas = $('mmOfficeCanvas');
  const list = $('mmOfficeList');
  const summary = $('mmOfficeSummary');
  // Old data is not shown as if it were current: no picture, no list.
  if (office.error || !office.data) {
    canvas.hidden = true;
    list.replaceChildren();
    summary.textContent = '';
    return;
  }
  const workers = office.data.workers;
  canvas.hidden = !workers.length;
  const counts = {};
  workers.forEach(w => { counts[w.state] = (counts[w.state] || 0) + 1; });
  const parts = ['busy', 'quiet', 'blocked', 'idle'].filter(s => counts[s]).map(s => `${counts[s]} ${OFFICE_STATE[s].label}`);
  summary.textContent = `${office.data.board} · ${parts.join(' · ') || '沒有 worker'}`;
  canvas.setAttribute('aria-label', `Kanban 辦公室：${parts.join('、') || '沒有 worker'}`);
  list.replaceChildren(...workers.map(w => {
    const li = _mmEl('li');
    const row = _mmEl('button', 'mm-office-row');
    row.type = 'button';
    row.title = '開啟 Kanban';
    row.onclick = () => switchPanel('kanban');
    const dot = _mmEl('span', 'mm-dot');
    dot.style.background = OFFICE_STATE[w.state].color;
    dot.setAttribute('aria-hidden', 'true');
    const body = _mmEl('span', 'mm-office-body');
    const name = _mmEl('strong', '', w.name);
    const line = _mmEl('span', 'mm-office-line', _officeLine(w));
    line.style.color = w.state === 'idle' ? '' : OFFICE_STATE[w.state].color;
    body.append(name, line);
    row.append(dot, body);
    li.append(row);
    return li;
  }));
}

async function loadOffice() {
  // A hidden kanban tab hides the office too; nothing to ask the server then.
  if (_officeHiddenByTabs()) return _officeRenderText();
  if (office.inFlight) return;
  office.inFlight = true;
  try {
    office.data = await api('/api/kanban/workers');
    office.error = '';
    office.hidden = false;
    _officeSync();
    // Drawn now, not on the next animation frame, which a background tab may not get.
    if (office.active) { _officeStep(0, performance.now()); _officeDraw(performance.now()); }
  } catch (e) {
    // Blocked by the admin policy: no office at all, as there is no kanban tab.
    if (e.status === 403) office.hidden = true;
    else office.error = `無法讀取 kanban worker：${e.message || e}`;
  } finally {
    office.inFlight = false;
  }
  _officeRenderText();
  _officeKick();
}

function _officeMount() {
  if (office.mounted) return;
  office.mounted = true;
  const reduce = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  office.still = !!(reduce && reduce.matches);
  if (reduce) reduce.addEventListener?.('change', e => { office.still = e.matches; _officeKick(); });
  const img = new Image();
  img.onload = () => { office.ready = true; _officeKick(); };
  img.src = OFFICE_ATLAS.src;
  office.atlas = img;
  document.addEventListener('visibilitychange', _officeKick);
  window.addEventListener('resize', _officeKick);
}

function startOffice() {
  _officeMount();
  office.active = true;
  _officeRenderText();
  loadOffice();
  clearInterval(office.timer);
  office.timer = setInterval(loadOffice, OFFICE_POLL_MS);
}

function stopOffice() {
  office.active = false;
  clearInterval(office.timer);
  clearTimeout(office.frame);
  cancelAnimationFrame(office.frame);
  office.frame = 0;
}
