"""Drive the installed wheel's front end in Chromium and check it renders.

    python overlay/browser_smoke.py <wheel> <python-version>

verify_wheel.py proves every vendored file is served; it cannot prove the
libraries work. A self-hosted library can 404 nothing and still be broken:
PDF.js imported by a relative path from a blob: module does not resolve, and a
library moved to a new major can change behaviour. This runs upstream's own
render paths — renderMermaidBlocks, renderKatexBlocks, loadPdfInline, Prism's
autoloader, xterm — in a real browser, and fails on any request that leaves
the machine. All of it under an admin policy that blocks every feature it may
block: none of them may break the chat, sessions, workspaces or the mind map.
Then the policy itself: a locked chip does not move, a settings panel the
policy hides has no way in, and without a usable policy the page says why.

Needs Playwright (`uv run --with playwright`) and its Chromium
(`playwright install --with-deps chromium`).
"""
from __future__ import annotations

import json
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from policy_fixture import isolated_env, launch_command, write_policy

WHEEL, PYV = Path(sys.argv[1]).resolve(), sys.argv[2]

# The first batch of blockable features (docs/admin-policy-design.md, §5), all at once.
POLICY = {"version": 1, "settings": {"hide_composer_yolo": True}, "hide_tabs": ["settings"],
          "block_features": ["kanban", "tasks", "memory", "insights", "logs", "terminal", "mcp", "extensions"],
          "allow_commands": ["new", "model", "status"]}

# Slash commands under allow_commands. No agent here: a skill and a bundle are
# put in the caches /api/skills and /api/commands/bundles would fill.
COMMAND_PROBE = r"""async () => {
  _skillCommandCache = [{name: 'smoke-skill', desc: 'x', source: 'skill', skillName: 'smoke-skill'}];
  _skillCommandCacheReady = true;
  _bundleCommandCache = [{name: 'smoke-bundle', desc: 'x', source: 'bundle', skillCount: 1}];
  _bundleCommandCacheReady = true;
  await loadAgentCommandMetadata();
  const names = (q) => getMatchingCommands(q).map(c => c.name);
  const out = {all: names(''), yo: names('yo'), smoke: names('smoke')};
  const real = window.fetch, sent = [];
  window.fetch = (input, init) => { sent.push(String(input && input.url || input)); return real(input, init); };
  const last = () => S.messages.slice(-2).map(m => [m.role, String(m.content)]);
  const typed = async (text, busy) => {
    S.busy = !!busy;
    $('msg').value = text;
    try { await send(); } finally { S.busy = false; }
    return {said: last(), composer: $('msg').value};
  };
  try {
    out.sent = {};
    for (const text of ['/yolo', '/smoke-skill do x', '/smoke-bundle', '/compact', '/use smoke-skill', '/reload-mcp'])
      out.sent[text] = await typed(text);
    out.busy = await typed('/yolo', true);
    out.help = await typed('/help');
    out.chat = sent.filter(u => /api\/(chat|commands\/exec|session\/yolo|commands\/bundles\/resolve)/.test(u));
  } finally { window.fetch = real; }
  out.passes = {};
  for (const text of ['/etc/hosts', '/status', '/new', '/help', 'plain']) out.passes[text] = !(await _horoRefuseBlockedCommand(text));
  out.skipAll = [document.documentElement.classList.contains('horo-no-yolo'),
                 getComputedStyle(document.getElementById('approvalSkipAll')).display];
  return out;
}"""

# Every way into the settings panel, with the policy hiding it.
POLICY_PROBE = r"""async () => {
  const settle = () => new Promise(r => setTimeout(r, 150));
  const out = {view: (await api('/api/settings')).horo_policy};
  _renderComposerSituationalControlChips();
  const chip = [...document.querySelectorAll('#composerSituationalControlsChips .tab-visibility-chip')]
    .find(c => c.classList.contains('chip-locked'));
  const before = window._composerControlVisibility && window._composerControlVisibility.hide_composer_yolo;
  out.chip = chip ? [chip.textContent, chip.getAttribute('aria-disabled'), chip.title] : null;
  if (chip) chip.click();
  out.toggled = before !== (window._composerControlVisibility && window._composerControlVisibility.hide_composer_yolo);
  out.free = !![...document.querySelectorAll('#composerSituationalControlsChips .tab-visibility-chip')]
    .find(c => !c.classList.contains('chip-locked'));
  await switchPanel('chat'); await settle();
  const tries = {};
  await switchPanel('settings'); await settle(); tries.switchPanel = _currentPanel;
  toggleSettings(); await settle(); tries.toggleSettings = _currentPanel;
  document.dispatchEvent(new KeyboardEvent('keydown', {key: ',', ctrlKey: true, metaKey: true, bubbles: true}));
  await settle(); tries.shortcut = _currentPanel;
  document.querySelector('.rail [data-panel="settings"]').click(); await settle(); tries.rail = _currentPanel;
  document.getElementById('providerQuotaChip').click(); await settle(); tries.quotaChip = _currentPanel;
  out.tries = tries;
  out.mainSettings = getComputedStyle(document.getElementById('mainSettings')).display;
  out.railHidden = [...document.querySelectorAll('[data-panel="settings"]')].every(el => el.classList.contains('nav-tab-hidden'));
  out.tabsHidden = ['kanban', 'tasks', 'memory', 'insights', 'logs']
    .filter(p => [...document.querySelectorAll(`[data-panel="${p}"]`)].every(el => el.classList.contains('nav-tab-hidden')));
  out.blocked = await fetch('api/kanban/board').then(r => r.status);
  return out;
}"""

# A one-page PDF with a line of text. pdf.js recovers the xref table itself.
PDF = b"""%PDF-1.4
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj
3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 100]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>endobj
4 0 obj<</Length 44>>stream
BT /F1 18 Tf 20 40 Td (horo smoke) Tj ET
endstream endobj
5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj
trailer<</Root 1 0 R>>
%%EOF
"""

PROBE = r"""async () => {
  const c = document.createElement('div');
  c.innerHTML = `
    <div class="mermaid-block">graph TD; A["start"] --> B["$$x^2$$"]</div>
    <div class="katex-block" data-katex="display">\\frac{a}{b}+\\sqrt{x^2}</div>
    <div class="pdf-preview-load" data-path="horo-smoke.pdf"></div>
    <pre><code class="language-python">def f(x):\n    return x</code></pre>`;
  document.body.appendChild(c);
  renderMermaidBlocks(c);
  renderKatexBlocks(c);
  loadPdfInline(c);
  Prism.highlightElement(c.querySelector('code'));
  const until = async (fn, ms = 30000) => {
    const t0 = Date.now();
    while (Date.now() - t0 < ms) { try { if (fn()) return true; } catch (e) {} await new Promise(r => setTimeout(r, 200)); }
    return false;
  };
  const out = {};
  out.mermaid = await until(() => c.querySelector('.mermaid-block svg'));
  out.mermaidMath = !!c.querySelector('.mermaid-block svg .katex, .mermaid-block svg math');
  out.katex = await until(() => c.querySelector('.katex-block .katex-display .katex-html'));
  out.pdf = await until(() => { const cv = c.querySelector('canvas.pdf-preview-canvas'); return cv && cv.width > 0; });
  out.prism = await until(() => c.querySelectorAll('code .token').length > 2);
  out.xterm = typeof Terminal === 'function' && !!new Terminal();
  out.mermaidVersion = typeof mermaid !== 'undefined' && mermaid.version ? String(mermaid.version) : '';
  out.pdfjsVersion = window._pdfjsLib ? window._pdfjsLib.version : '';
  out.katexVersion = typeof katex !== 'undefined' ? katex.version : '';
  // Left in the body, it squeezes the page's layout for the checks after it.
  c.remove();
  return out;
}"""

# The mind map reads state.db directly. One session a person is in, one that is not,
# both still open: finished sessions start collapsed.
MINDMAP_DB = """
CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT, title TEXT, parent_session_id TEXT, end_reason TEXT,
  ended_at REAL, started_at REAL, last_activity_at REAL, last_activity_description TEXT, message_count INTEGER);
CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT, content TEXT, timestamp REAL);
"""


def seed_mindmap(hermes_home: Path) -> None:
    now = time.time()
    # A second profile, so a tab can be left believing it is on the wrong one. Without
    # the agent installed upstream lists only default, so the map shows none of it.
    for home, rows in ((hermes_home, (("smoke-human", "desktop"), ("smoke-cron", "cron"))),
                       (hermes_home / "profiles" / "smoke-second", (("smoke-second", "desktop"),))):
        home.mkdir(parents=True, exist_ok=True)
        (home / "config.yaml").touch()
        with sqlite3.connect(home / "state.db") as db:
            db.executescript(MINDMAP_DB)
            for sid, source in rows:
                db.execute("INSERT INTO sessions VALUES (?,?,?,NULL,NULL,NULL,?,?,NULL,1)", (sid, source, sid, now, now))
                db.execute("INSERT INTO messages (session_id, role, content, timestamp) VALUES (?,'user','smoke',?)",
                           (sid, now))


# The office's stand-in board: one worker in each state.
OFFICE_BOARD = {"board": "default", "now": 0, "quiet_seconds": 600, "workers": [
    {"name": "alice", "state": "busy", "running": [{"id": "t1", "title": "寫報告", "since": 0, "quiet_seconds": 5}],
     "running_count": 1, "blocked": [], "blocked_count": 0, "queued_count": 1},
    {"name": "bob", "state": "quiet", "running": [{"id": "t2", "title": "跑測試", "since": 0, "quiet_seconds": 1500}],
     "running_count": 1, "blocked": [], "blocked_count": 0, "queued_count": 0},
    {"name": "carol", "state": "blocked", "running": [], "running_count": 0,
     "blocked": [{"id": "t3", "title": "等核准"}], "blocked_count": 1, "queued_count": 0},
    {"name": "dave", "state": "idle", "running": [], "running_count": 0, "blocked": [], "blocked_count": 0,
     "queued_count": 0},
]}
OFFICE_PROBE = r"""async () => {
  await loadOffice();
  for (let i = 0; i < 50 && !office.ready; i++) await new Promise(r => setTimeout(r, 100));
  _officeDraw(performance.now());
  const canvas = document.getElementById('mmOfficeCanvas');
  // Some pixel of the floor is drawn: the art loaded and the scene painted.
  const px = canvas.getContext('2d').getImageData(canvas.width / 2, canvas.height / 2, 1, 1).data;
  return {
    rows: [...document.querySelectorAll('#mmOfficeList strong')].map(e => e.textContent),
    colours: [...document.querySelectorAll('#mmOfficeList .mm-office-line')].map(e => e.style.color),
    summary: document.getElementById('mmOfficeSummary').textContent,
    drawn: px[3] === 255, art: office.atlas.naturalWidth === OFFICE_ATLAS.w,
    // Two rows of desks and the lounge, at whatever scale the panel allows.
    height: Math.round(canvas.height * OFFICE_W / canvas.width),
    error: document.getElementById('mmOfficeError').hidden,
  };
}"""
RENAME_PROBE = r"""async () => {
  const opened = () => document.body.classList.contains('mm-modal') && !document.body.classList.contains('mm-loading');
  const until = async test => { for (let i = 0; i < 75 && !test(); i++) await new Promise(r => setTimeout(r, 200)); };
  const out = {};
  // A WebUI session: one click, a new title, Enter.
  await _mmNewSession('default');
  await until(opened);
  const sid = S.session.session_id;
  document.querySelector('.mm-modal-title').click();
  const input = document.querySelector('.mm-modal-title-input');
  input.value = '煙霧測試標題';
  input.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
  await until(() => !mm.renaming);
  out.draft = (await api(`/api/session?session_id=${sid}&messages=0&resolve_model=0`)).session.title;
  out.bar = document.querySelector('.mm-modal-title').textContent;
  _mmCloseModal();
  // An imported desktop session: renamed the same way, and the map's card follows.
  await _mmOpen(mm.data.sessions.find(s => s.id === 'smoke-human'));
  await until(opened);
  document.querySelector('.mm-modal-title').click();
  const imported = document.querySelector('.mm-modal-title-input');
  imported.value = '桌面會話';
  imported.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
  await until(() => !mm.renaming);
  await loadMindmap();
  out.card = mm.data.sessions.find(s => s.id === 'smoke-human').title;
  // A read-only session opens no editor.
  S.session.read_only = true;
  document.querySelector('.mm-modal-title').click();
  out.refused = !document.querySelector('.mm-modal-title-input');
  S.session.read_only = false;
  _mmCloseModal();
  return out;
}"""

# Long transcripts (overlay/chat/horo_rows.js): messages far off screen are skipped at
# the very height they have, nothing on screen is, and a redraw while reading old
# messages leaves the view where it was, diagrams above it included.
ROWS_PROBE = r"""async () => {
  const wait = (ms) => new Promise(r => setTimeout(r, ms));
  if (_currentPanel !== 'chat') await switchPanel('chat');
  if (!S.session) await newSession();
  const el = $('messages'), inner = $('msgInner'), saved = S.messages, out = {};
  const msgs = [];
  for (let i = 0; i < 100; i++) {
    msgs.push({role: 'user', content: `問題 ${i}：` + '說明。'.repeat(i % 40), timestamp: 1e9 + i * 10});
    msgs.push({role: 'assistant', timestamp: 1e9 + i * 10 + 1, content: `回答 ${i}\n\n` + '內容 '.repeat(20 + i % 9 * 60)
      + (i === 5 ? '\n\n```mermaid\ngraph TD; A-->B-->C\n```' : '') + (i % 7 ? '' : '\n\n```python\nx = 1\n```')});
  }
  S.messages = msgs;
  renderMessages();
  for (let i = 0; i < 100 && !inner.querySelector('.mermaid-block svg, .mermaid-rendered svg'); i++) await wait(100);
  el.scrollTop = el.scrollHeight / 2;
  await wait(900);
  const rows = () => [...inner.children].filter(r => r.classList.contains('msg-row'));
  const at = () => { const t = el.getBoundingClientRect().top;
    const row = rows().find(r => r.getBoundingClientRect().bottom > t + 1);
    return [row.textContent.slice(0, 14), row.getBoundingClientRect().top - t]; };
  const before = at(), tall = el.scrollHeight;
  renderMessages({preserveScroll: true});
  out.skippedAtOnce = rows().filter(r => r.style.contentVisibility).length;
  await wait(900);
  const after = at();
  out.stayed = before[0] === after[0] && Math.abs(before[1] - after[1]) <= 1 && Math.abs(el.scrollHeight - tall) <= 1;
  out.where = [before, after, tall, el.scrollHeight];
  const view = el.getBoundingClientRect(), box = r => r.getBoundingClientRect();
  out.inView = rows().filter(r => box(r).bottom > view.top && box(r).top < view.bottom && r.style.contentVisibility).length;
  const reserved = rows().map(r => box(r).height);
  rows().forEach(r => { r.style.contentVisibility = ''; });
  out.wrong = rows().filter((r, i) => Math.abs(box(r).height - reserved[i]) > 0.5).length;
  S.messages = saved;
  renderMessages();
  return out;
}"""

# The chat view's aids (overlay/chat/horo_chat.js) on a long, virtualized transcript
# put in place of the session's messages and restored after: the rail has a tick per
# message a person sent, sampled when they would crowd, and reaches unmounted rows;
# the composer's expand button holds its height against autoResize until let go.
CHAT_PROBE = r"""async () => {
  const wait = (ms) => new Promise(r => setTimeout(r, ms));
  const until = async (fn, ms = 5000) => {
    const t0 = Date.now();
    while (Date.now() - t0 < ms) { try { if (fn()) return true; } catch (e) {} await wait(50); }
    return false;
  };
  const out = {};
  if (typeof _currentPanel !== 'undefined' && _currentPanel !== 'chat') await switchPanel('chat');
  if (!S.session) await newSession();
  const box = document.getElementById('messages');
  const railEl = () => document.getElementById('horoMsgRail');
  const wrap = () => document.querySelector('.horo-msg-rail-wrap');
  const saved = {messages: S.messages, virt: window._virtualizeTranscript};
  // A long transcript, virtualized: most rows are not mounted.
  const N = 120, msgs = [];
  for (let i = 0; i < N; i++) {
    msgs.push({role: 'user', content: `問題 ${i + 1}：` + '請說明這一段。'.repeat(1 + i % 3), timestamp: 1e9 + i * 10});
    msgs.push({role: 'assistant', content: `回答 ${i + 1}\n\n` + '內容 '.repeat(120), timestamp: 1e9 + i * 10 + 1});
  }
  window._virtualizeTranscript = true;
  S.messages = msgs;
  _messageVirtualWindowKey = '';
  renderMessages();
  scrollToBottom();
  await until(() => !wrap().hidden && railEl().getAttribute('aria-valuemax') === String(N));
  await wait(400);
  const trackH = document.querySelector('.horo-msg-rail-track').clientHeight;
  out.rail = {
    shown: !wrap().hidden && getComputedStyle(wrap()).display !== 'none',
    max: railEl().getAttribute('aria-valuemax'),
    ticks: document.querySelectorAll('.horo-msg-tick').length,
    cap: Math.max(1, Math.floor(trackH / HoroChat.RAIL_MIN_GAP)),
    dense: wrap().classList.contains('is-dense'),
    mounted: document.querySelectorAll('#msgInner [data-msg-idx]').length,
    firstMounted: !!document.getElementById('msg-user-0'),
    current: railEl().getAttribute('aria-valuenow'),
  };
  // Hover shows the start of the message.
  const tr = document.querySelector('.horo-msg-rail-track').getBoundingClientRect();
  railEl().dispatchEvent(new PointerEvent('pointermove', {bubbles: true, clientX: tr.left + 4, clientY: tr.top + 1}));
  const tip = document.getElementById('horoMsgRailTip');
  out.tip = {shown: !tip.hidden, text: tip.textContent};
  railEl().dispatchEvent(new PointerEvent('pointerleave', {bubbles: true}));
  out.tipGone = tip.hidden;
  // A click on the first tick reaches the unmounted first message.
  railEl().dispatchEvent(new MouseEvent('click', {bubbles: true, clientX: tr.left + 4, clientY: tr.top + 1}));
  const inView = (id) => {
    const r = document.getElementById(id); if (!r) return false;
    const a = r.getBoundingClientRect(), b = box.getBoundingClientRect();
    return a.top >= b.top - 1 && a.top < b.bottom - 20;
  };
  out.jumpFirst = await until(() => inView('msg-user-0'), 6000);
  await wait(500);
  out.currentAfterJump = railEl().getAttribute('aria-valuenow');
  // A middle one, by keyboard: focus, End, a few Ups, Enter.
  railEl().focus();
  for (const key of ['End', 'ArrowUp', 'ArrowUp', 'Enter']) railEl().dispatchEvent(new KeyboardEvent('keydown', {key, bubbles: true}));
  out.jumpKeys = await until(() => inView(`msg-user-${(N - 3) * 2}`), 6000);
  railEl().blur();
  // A new message gets a tick.
  S.messages = msgs.concat([{role: 'user', content: '新的問題', timestamp: 2e9}]);
  renderMessages();
  out.afterSend = await until(() => railEl().getAttribute('aria-valuemax') === String(N + 1));
  // A truncated history offers to load the rest.
  _messagesTruncated = true; renderMessages();
  out.more = await until(() => !document.getElementById('horoMsgRailMore').hidden);
  _messagesTruncated = false; renderMessages();
  out.moreGone = await until(() => document.getElementById('horoMsgRailMore').hidden);
  // Composer expand.
  const ta = document.getElementById('msg'), btn = document.getElementById('horoComposerExpand');
  const h = () => Math.round(ta.getBoundingClientRect().height);
  ta.value = 'one line'; autoResize();
  const small = h();
  out.btn = {label: btn.getAttribute('aria-label'), title: btn.title, expanded: btn.getAttribute('aria-expanded'),
             inBox: btn.parentElement.id === 'composerBox'};
  btn.click();
  const big = h();
  ta.value = 'x'; autoResize(); ta.dispatchEvent(new Event('input', {bubbles: true}));
  await wait(100);
  const bigAfter = h();
  out.expanded = {small, big, bigAfter, label: btn.getAttribute('aria-label'), state: btn.getAttribute('aria-expanded')};
  btn.click();
  ta.value = 'a\nb\nc\nd'; autoResize();
  const back = h();
  ta.value = ''; autoResize();
  out.collapsed = {back, empty: h(), label: btn.getAttribute('aria-label'), state: btn.getAttribute('aria-expanded')};
  // Leave the page as it was.
  S.messages = saved.messages; window._virtualizeTranscript = saved.virt;
  _messageVirtualWindowKey = ''; renderMessages();
  return out;
}"""

failures: list[str] = []


def check(cond: bool, label: str, detail: str = "") -> None:
    print(f"  {'ok  ' if cond else 'FAIL'} {label}{(' — ' + detail) if detail else ''}")
    if not cond:
        failures.append(label)


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    venv, home = tmp / "venv", tmp / "home"
    home.mkdir()
    seed_mindmap(home / ".hermes")
    subprocess.run(["uv", "venv", "-q", "--python", PYV, str(venv)], check=True)
    subprocess.run(["uv", "pip", "install", "-q", "--python", str(venv / "bin" / "python"), str(WHEEL)], check=True)
    py = venv / "bin" / "python"
    site = Path(subprocess.check_output([str(py), "-c", "import api,pathlib;print(pathlib.Path(api.__file__).parent.parent)"],
                                        text=True).strip())
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    policy_file = tmp / "admin" / "webui-policy.json"
    policy_file.parent.mkdir()
    write_policy(policy_file, POLICY)
    env = {**isolated_env(os.environ, home), "HERMES_WEBUI_HOST": "127.0.0.1", "HERMES_WEBUI_PORT": str(port),
           "HORO_WEBUI_POLICY": str(policy_file)}
    log = tmp / "server.log"
    proc = subprocess.Popen(launch_command(py, site, policy_file), cwd=tmp, env=env,
                            stdout=log.open("w"), stderr=subprocess.STDOUT, start_new_session=True)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(120):
            try:
                if urllib.request.urlopen(base + "/health", timeout=2).status == 200:
                    break
            except OSError:
                time.sleep(0.5)
        print(f"[smoke] Python {PYV}, Chromium")
        external, errors = [], []
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context()
            page = context.new_page()

            def on_request(req):
                host = urlsplit(req.url).hostname
                if req.url.startswith(("http:", "https:")) and host not in ("127.0.0.1", "localhost"):
                    external.append(req.url)
            page.on("request", on_request)
            page.on("pageerror", lambda e: errors.append(str(e)))
            # The PDF comes from the workspace through /api/media; serve a fixture.
            page.route("**/api/media?path=horo-smoke.pdf*",
                       lambda route: route.fulfill(status=200, body=PDF, content_type="application/pdf"))
            # Requests leaving the machine are recorded above and then refused,
            # as they would be air-gapped.
            page.route(lambda url: urlsplit(url).hostname not in ("127.0.0.1", "localhost"),
                       lambda route: route.abort())
            page.goto(base + "/", wait_until="load")
            page.wait_for_function("typeof renderMermaidBlocks === 'function' && typeof Prism !== 'undefined'",
                                   timeout=30000)
            # A page load lands on the mind map; the render probe needs the chat view.
            try:
                page.wait_for_function("() => S._bootReady && _currentPanel === 'mindmap'", timeout=15000)
                landed = True
            except Exception:
                landed = False
            page.evaluate("switchPanel('chat')")
            out = page.evaluate(PROBE)
            page.evaluate("switchPanel('mindmap')")
            page.wait_for_selector(".mm-card", timeout=15000)
            map_requests: list[str] = []
            on_map_request = lambda req: map_requests.append(req.url)
            page.on("request", on_map_request)
            # Dispatched, not clicked: a fresh home sits behind the onboarding dialog.
            page.evaluate("document.querySelector('.mm-card').click()")
            page.wait_for_selector(".mm-card.mm-selected", timeout=5000)
            mindmap = page.evaluate("""() => ({
              cards: [...document.querySelectorAll('.mm-card')].map(c => c.dataset.sid),
              chat: getComputedStyle(document.getElementById('mainChat')).display,
              nav: [...document.querySelectorAll('.rail .nav-tab[data-panel]')].slice(0, 2).map(b => b.dataset.panel),
            })""")
            page.remove_listener("request", on_map_request)
            refused = page.evaluate("""() => fetch('api/horo/overview', {headers: {'X-Horo-Profile': 'nobody'}})
              .then(r => r.status)""")
            # The policy blocks kanban, so there is no office; then one from a stand-in board.
            page.wait_for_function("() => document.getElementById('mmOffice').hidden", timeout=15000)
            office_blocked = page.evaluate("_getHiddenTabs().includes('kanban')")
            # As if kanban were allowed: the tab shown, the board answered by the stand-in.
            page.evaluate("window._smokeHiddenTabs = _getHiddenTabs;"
                          " _getHiddenTabs = () => _smokeHiddenTabs().filter(t => t !== 'kanban')")
            page.route("**/api/kanban/workers", lambda route: route.fulfill(
                status=200, content_type="application/json", body=json.dumps(OFFICE_BOARD)))
            office_view = page.evaluate(OFFICE_PROBE)
            page.unroute("**/api/kanban/workers")
            page.route("**/api/kanban/workers", lambda route: route.fulfill(
                status=503, content_type="application/json", body=json.dumps({"error": "無法讀取 kanban board"})))
            office_down = page.evaluate("""async () => {
              await loadOffice();
              return {error: document.getElementById('mmOfficeError').textContent,
                      canvas: document.getElementById('mmOfficeCanvas').hidden,
                      rows: document.querySelectorAll('#mmOfficeList li').length};
            }""")
            page.unroute("**/api/kanban/workers")
            page.evaluate("_getHiddenTabs = _smokeHiddenTabs; loadOffice()")
            fresh = page.evaluate("mm.data.sessions[0].imported")
            page.evaluate("_mmOpen(mm.data.sessions[0])")
            page.wait_for_function("() => document.body.classList.contains('mm-modal')"
                                   " && !document.body.classList.contains('mm-loading')", timeout=15000)
            modal = page.evaluate("""() => ({
              // Gaps to the map column's inside edges: left, right, bottom.
              full: (m => { const b = m.getBoundingClientRect(), c = document.getElementById('mainChat').getBoundingClientRect();
                return [c.left - b.left - m.clientLeft, b.left + m.clientLeft + m.clientWidth - c.right,
                        b.top + m.clientTop + m.clientHeight - c.bottom].map(Math.round); })(
                document.querySelector('main.main')),
              rail: !document.querySelector('.rail').inert && document.querySelector('.rail').getBoundingClientRect().width > 0,
              session: S.session.session_id === mm.modal, behind: document.getElementById('mainMindmap').inert,
              panel: _currentPanel, close: document.getElementById('mmModalClose').getAttribute('aria-label'),
              centred: ((h, b) => Math.abs(h.left + h.width / 2 - (b.left + b.width / 2)) < 2)(
                document.querySelector('.mm-modal-heading').getBoundingClientRect(),
                document.getElementById('mmModalBar').getBoundingClientRect()),
            })""")
            # The second Esc comes before the refresh that closing starts has answered.
            page.evaluate("""() => { const load = loadMindmap;
              loadMindmap = () => new Promise(r => setTimeout(r, 300)).then(load)
                .finally(() => setTimeout(() => { window._smokeRefreshed = true; }, 50));
              window._smokeRestoreLoad = () => { loadMindmap = load; }; }""")
            page.keyboard.press("Escape")
            page.wait_for_function("() => !document.body.classList.contains('mm-modal')", timeout=5000)
            kept = page.evaluate("mm.selected === mm.data.sessions[0].id")
            page.keyboard.press("Escape")
            page.wait_for_function("() => window._smokeRefreshed", timeout=15000)
            let_go = page.evaluate("""() => { _smokeRestoreLoad();
              return mm.selected === null && !document.querySelector('.mm-card.mm-selected'); }""")
            # The centre sits at a fixed place in the view (MM_ME_AT), at both ends of the scroll.
            level = page.evaluate("""async () => {
              const view = document.getElementById('mmMap');
              const at = async top => {
                view.scrollTop = top;
                await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                const me = document.getElementById('mmMe').getBoundingClientRect();
                const place = view.getBoundingClientRect().top + view.clientTop + view.clientHeight * MM_ME_AT;
                return Math.round(me.top + me.height / 2 - place);
              };
              const out = [await at(0), await at(1e6)];
              view.scrollTop = 0;
              return out;
            }""")
            # The centre's halves: left lengthens, right shortens, both stop at the ends;
            # the choice is stored and read back on the next load.
            steps = page.evaluate("""() => {
              const longer = document.getElementById('mmMeLonger'), shorter = document.getElementById('mmMeShorter');
              const out = [];
              longer.click(); out.push(mm.hours, longer.disabled);
              longer.click(); out.push(mm.hours);
              shorter.click(); shorter.click(); out.push(mm.hours);
              const stored = JSON.parse(localStorage.getItem(MM_STORE_KEY)).hours;
              mm.hours = 6; _mmLoadStore(); out.push(stored, mm.hours);
              ['mmMeShorter', 'mmMeShorter', 'mmMeShorter', 'mmMeShorter'].forEach(id => document.getElementById(id).click());
              out.push(mm.hours, shorter.disabled);
              document.querySelector('[data-mm-hours="72"]').click();
              return out;
            }""")
            # A profile whose only session is older than the range is left off the map.
            pruned = page.evaluate("""() => {
              const s = mm.data.sessions.find(s => s.id === 'smoke-human');
              const pills = () => document.querySelectorAll('.mm-profile-pill').length;
              // Selected cards always show; closing a workspace reselects its card late.
              _mmDeselect();
              const {last_activity_at: at, status} = s;
              const out = [pills()];
              // Idle too: a running session stays on the map however old.
              Object.assign(s, {last_activity_at: Date.now() / 1000 - 30 * 86400, status: 'idle'});
              _mmRender();
              // The centre stays, alone, so a wider range is one click away.
              out.push(pills(), !document.getElementById('mmEmpty').hidden,
                       document.getElementById('mmMe').getBoundingClientRect().width > 0,
                       document.getElementById('mmEdges').children.length);
              Object.assign(s, {last_activity_at: at, status});
              _mmRender();
              out.push(pills());
              return out;
            }""")
            page.evaluate("document.querySelector('.mm-card')"
                          ".dispatchEvent(new MouseEvent('dblclick', {bubbles: true}))")
            page.wait_for_function("() => document.body.classList.contains('mm-modal')"
                                   " && !document.body.classList.contains('mm-loading')", timeout=15000)
            card_open = page.evaluate("S.session.session_id === document.querySelector('.mm-card').dataset.sid")
            page.keyboard.press("Escape")
            page.wait_for_function("() => !document.body.classList.contains('mm-modal')", timeout=5000)
            opened = "() => document.body.classList.contains('mm-modal') && !document.body.classList.contains('mm-loading')"
            new_chat = []
            for _ in range(2):
                page.evaluate("document.querySelector('.mm-profile-pill')"
                              ".dispatchEvent(new MouseEvent('dblclick', {bubbles: true}))")
                page.wait_for_function(opened, timeout=15000)
                new_chat.append(page.evaluate("""() => ({
                  id: S.session.session_id, modal: mm.modal === S.session.session_id,
                  profile: S.session.profile || 'default', empty: !S.messages.length,
                })"""))
                page.keyboard.press("Escape")
                page.wait_for_function("() => !document.body.classList.contains('mm-modal')", timeout=5000)
            # Every tab shares the profile cookie. Another tab switching it leaves this
            # one believing it is still on default, where upstream skips the switch.
            stale = page.evaluate("""async () => {
              const otherTab = name => api('/api/profile/switch', {method: 'POST', body: JSON.stringify({name})});
              const server = async () => (await api('/api/profile/active')).name;
              const out = {believed: S.activeProfile};
              await otherTab('smoke-second');
              out.moved = await server();
              await _mmOpen(mm.data.sessions.find(s => s.id === 'smoke-human'));
              out.open = mm.modal === 'smoke-human' && S.session.session_id === 'smoke-human';
              out.server = await server();
              // And while the workspace is open: coming back to this tab takes the profile back.
              await otherTab('smoke-second');
              window.dispatchEvent(new Event('focus'));
              for (let i = 0; i < 25 && await server() !== 'default'; i++) await new Promise(r => setTimeout(r, 200));
              out.held = await server();
              _mmCloseModal();
              return out;
            }""")
            # The card has been opened, so the WebUI holds a copy: the next open shows it
            # first and imports behind it, in the window chosen on the map.
            later = page.evaluate("""async () => {
              await loadMindmap();
              const s = mm.data.sessions.find(s => s.id === 'smoke-human');
              const tail = document.getElementById('mmTail');
              tail.value = '10';
              tail.dispatchEvent(new Event('change'));
              // Away first: reopening the session already loaded requests nothing.
              await loadSession(mm.drafts.default);
              const seen = [];
              const real = api;
              api = (path, opts) => {
                seen.push(`${path.startsWith('/api/session/import_cli') ? 'import' : /messages=1/.test(path) ? 'load' : 'other'}`
                          + `${document.body.classList.contains('mm-loading') ? '' : '+shown'}`
                          + `${/msg_limit=10&/.test(path) ? '+10' : ''}`);
                return real(path, opts);
              };
              try {
                await _mmOpen(s);
                for (let i = 0; i < 25 && !seen.some(x => x.startsWith('import')); i++) await new Promise(r => setTimeout(r, 200));
              } finally {
                api = real;
              }
              _mmCloseModal();
              return {imported: s.imported, seen: seen.filter(x => !x.startsWith('other')),
                      stored: localStorage.getItem('horo-initial-messages')};
            }""")
            # The workspace title renames the session; a read-only one refuses.
            renamed = page.evaluate(RENAME_PROBE)
            policy = page.evaluate(POLICY_PROBE)
            commands = page.evaluate(COMMAND_PROBE)
            long_chat = page.evaluate(ROWS_PROBE)
            chat_aids = page.evaluate(CHAT_PROBE)
            # A phone: no rail, the expand button inside the composer, nothing wider than the screen.
            page.set_viewport_size({"width": 375, "height": 760})
            phone = page.evaluate("""() => {
              const b = document.getElementById('horoComposerExpand').getBoundingClientRect();
              const box = document.getElementById('composerBox').getBoundingClientRect();
              return {rail: getComputedStyle(document.querySelector('.horo-msg-rail-wrap')).display,
                      inside: b.width > 0 && b.left >= box.left && b.right <= box.right && b.top >= box.top,
                      wide: document.scrollingElement.scrollWidth - innerWidth};
            }""")
            page.set_viewport_size({"width": 1280, "height": 720})
            # The first paint, before /api/settings: from the cached policy.
            early = context.new_page()  # same storage: the cached policy
            early.route(lambda url: urlsplit(url).hostname not in ("127.0.0.1", "localhost"), lambda route: route.abort())
            early.goto(base + "/?panel=settings", wait_until="domcontentloaded")
            first_paint = early.evaluate("""() => [...document.querySelectorAll('[data-panel="settings"]')]
              .every(el => el.classList.contains('nav-tab-hidden'))""")
            early.wait_for_function("() => S._bootReady", timeout=30000)
            url_panel = early.evaluate("_currentPanel")
            early.close()
            main_errors = list(errors)
            # Without a usable policy: the page says why, and recovers once it is fixed.
            write_policy(policy_file, "{ broken")
            page.reload(wait_until="load")
            page.wait_for_selector("#horoPolicyBlocked", timeout=30000)
            blocked_page = page.evaluate("""() => ({
              path: document.querySelector('#horoPolicyBlocked .horo-policy-path').textContent,
              reason: document.querySelector('#horoPolicyBlocked .horo-policy-reason').textContent,
              shown: document.getElementById('horoPolicyBlocked').getBoundingClientRect().width > 0,
            })""")
            write_policy(policy_file, POLICY)
            page.reload(wait_until="load")
            page.wait_for_function("() => S._bootReady", timeout=30000)
            recovered = page.evaluate("!document.getElementById('horoPolicyBlocked')")
            browser.close()
        print(f"  libraries: mermaid {out['mermaidVersion'] or '?'}, pdf.js {out['pdfjsVersion'] or '?'}, "
              f"katex {out['katexVersion'] or '?'}")
        check(out["mermaid"], "Mermaid renders a diagram")
        check(out["mermaidMath"], "Mermaid renders math through its bundled KaTeX")
        check(out["katex"], "KaTeX renders display math")
        check(out["pdf"], "PDF.js renders a page to canvas")
        check(out["prism"], "Prism highlights Python via its autoloader")
        check(out["xterm"], "xterm constructs a terminal")
        check(mindmap["cards"] == ["smoke-human"], "mind map shows only the session a person is in", str(mindmap["cards"]))
        check(landed, "a page load opens on the mind map")
        check(mindmap["chat"] == "none", "mind map replaces the chat view")
        check(not map_requests, "selecting a card makes no request", ", ".join(map_requests[:3]))
        check(mindmap["nav"] == ["mindmap", "chat"], "mind map comes first in the navigation", str(mindmap["nav"]))
        check(office_blocked, "no kanban office while the policy blocks kanban")
        check(office_view == {"rows": ["alice", "bob", "carol", "dave"],
                              "colours": ["rgb(29, 78, 216)", "rgb(180, 83, 9)", "rgb(185, 28, 28)", ""],
                              "summary": "default · 1 忙碌 · 1 沒有動靜 · 1 卡住 · 1 閒置",
                              "drawn": True, "art": True, "height": 244, "error": True},
              "the kanban office draws each worker's state and lists it in words", str(office_view))
        check(office_down == {"error": "無法讀取 kanban worker：無法讀取 kanban board", "canvas": True, "rows": 0},
              "an unreadable board shows an error, not an idle office", str(office_down))
        check(renamed == {"draft": "煙霧測試標題", "bar": "煙霧測試標題", "card": "桌面會話", "refused": True},
              "the workspace title renames the session, and a read-only one refuses", str(renamed))
        check(refused == 403, "an unknown profile in X-Horo-Profile is refused", str(refused))
        check(modal == {"full": [0, 0, 0], "rail": True, "session": True, "behind": True, "panel": "mindmap",
                       "close": "關閉工作區", "centred": True},
              "workspace covers the map, leaves the rail usable, title centred, with a close button", str(modal))
        check(kept, "Esc closes the workspace and keeps the card selected")
        check(let_go, "Esc again lets go of it, though the refresh comes later")
        check(all(abs(off) <= 2 for off in level), "the centre stays at its place in the view",
              f"offsets {level} px")
        check(steps == [168, True, 168, 48, 48, 48, 6, True], "the centre's halves step the range, stop at the ends, and it is kept", str(steps))
        check(pruned == [1, 0, True, True, 0, 1],
              "a profile with nothing in the time range is left off; the centre stays", str(pruned))
        check(card_open, "double-clicking a card opens its workspace")
        first = new_chat[0]
        check(first["id"] != "smoke-human" and first["modal"] and first["profile"] == "default" and first["empty"],
              "double-clicking a profile opens a new session in its workspace", str(first))
        check(new_chat[1]["id"] == first["id"], "an unused new session is reused, not duplicated", str(new_chat))
        check(stale == {"believed": "default", "moved": "smoke-second", "open": True, "server": "default", "held": "default"},
              "a card opens in its own profile after another tab switched profile, and keeps it", str(stale))
        check(fresh is False, "a session the WebUI never opened is imported before it opens", str(fresh))
        check(later == {"imported": True, "seen": ["load+10", "import+shown"], "stored": "10"},
              "an imported session opens before its import, in the window set on the map", str(later))
        check(policy["view"] == {"path": str(policy_file), "settings": ["hide_composer_yolo"],
                                 "hide_tabs": ["settings", "kanban", "tasks", "memory", "insights", "logs"],
                                 "block_features": POLICY["block_features"],
                                 "allow_commands": ["model", "new", "status"], "deny_commands": ["yolo"]},
              "the page receives what the policy locks", str(policy["view"]))
        check(bool(policy["chip"]) and "YOLO" in policy["chip"][0].upper() and policy["chip"][1:] == ["true", "由管理員設定"]
              and not policy["toggled"] and policy["free"],
              "a locked composer chip is marked and does not move; the others are not locked",
              f"{policy['chip']} toggled={policy['toggled']} free={policy['free']}")
        check(set(policy["tries"].values()) == {"chat"} and policy["mainSettings"] == "none" and policy["railHidden"],
              "a settings panel the policy hides has no way in", f"{policy['tries']} {policy['mainSettings']}")
        check(policy["tabsHidden"] == ["kanban", "tasks", "memory", "insights", "logs"] and policy["blocked"] == 403,
              "blocked features' tabs are hidden and their API refused", f"{policy['tabsHidden']} {policy['blocked']}")
        allowed = {"help", "new", "model", "status"}
        check(set(commands["all"]) == allowed and not commands["yo"] and not commands["smoke"],
              "the dropdown offers only allowed commands (and /help)", str(commands["all"]))
        blocked_said = {t: r for t, r in commands["sent"].items()
                        if r["said"] != [["user", t], ["assistant", f"此指令已被管理員停用：`{t.split()[0]}`"]] or r["composer"]}
        check(not blocked_said, "a blocked command, skill or bundle shows the admin message", str(blocked_said)[:300])
        check(commands["busy"]["said"][-1][1].startswith("此指令已被管理員停用"), "a blocked command is refused while busy too",
              str(commands["busy"]))
        check(not commands["chat"], "a blocked command reaches neither the agent nor its endpoint", str(commands["chat"]))
        help_text = commands["help"]["said"][-1][1]
        check("/new" in help_text and "/model" in help_text and "/yolo" not in help_text and "/clear" not in help_text,
              "/help lists only the allowed commands", help_text[:200])
        check(all(commands["passes"].values()), "allowed commands and text like /etc/hosts are not refused",
              str(commands["passes"]))
        check(commands["skipAll"] == [True, "none"], "the approval card's skip-all is hidden with /yolo blocked",
              str(commands["skipAll"]))
        check(first_paint and url_panel != "settings", "settings stays hidden on the first paint and from ?panel=settings",
              f"first paint {first_paint}, landed on {url_panel}")
        check(blocked_page["shown"] and blocked_page["path"] == str(policy_file) and "JSON" in blocked_page["reason"],
              "without a usable policy the page names the policy and the reason", str(blocked_page))
        check(recovered, "a fixed policy recovers on reload, without restarting the server")
        rail = chat_aids["rail"]
        check(rail["shown"] and rail["max"] == "120" and 1 <= rail["ticks"] <= rail["cap"] and rail["dense"]
              and not rail["firstMounted"] and rail["current"] == "120",
              "the rail has a place for each of 120 messages, draws no more ticks than fit, marks the last", str(rail))
        check(long_chat["skippedAtOnce"] > 150 and long_chat["wrong"] == 0 and long_chat["inView"] == 0,
              "a long transcript skips messages off screen, at their real height", str(long_chat))
        check(long_chat["stayed"], "a redraw leaves a reader of old messages in place", str(long_chat["where"]))
        check(chat_aids["tip"] == {"shown": True, "text": "1 / 120問題 1：請說明這一段。"} and chat_aids["tipGone"],
              "hovering the rail previews the message", str(chat_aids["tip"]))
        check(chat_aids["jumpFirst"] and chat_aids["currentAfterJump"] == "1" and chat_aids["jumpKeys"],
              "the rail jumps to an unmounted message, by click and by keyboard", str(chat_aids))
        check(chat_aids["afterSend"] and chat_aids["more"] and chat_aids["moreGone"],
              "a new message gets a tick; a truncated history offers the rest", str(chat_aids))
        grow, back = chat_aids["expanded"], chat_aids["collapsed"]
        check(chat_aids["btn"] == {"label": "放大輸入框", "title": "放大輸入框", "expanded": "false", "inBox": True}
              and grow["big"] > 250 and grow["bigAfter"] == grow["big"] and grow["state"] == "true"
              and grow["label"] == "還原輸入框高度" and back["state"] == "false" and grow["small"] < back["back"] < grow["big"]
              and back["empty"] == grow["small"],
              "the composer expands, autoResize leaves it expanded, and resizes it again once collapsed",
              f"{chat_aids['btn']} {grow} {back}")
        check(phone == {"rail": "none", "inside": True, "wide": 0}, "on a phone the rail is hidden and the composer fits",
              str(phone))
        check(not external, "no request leaves the machine", ", ".join(sorted(set(external))[:4]))
        check(not main_errors, "no uncaught page errors", " | ".join(main_errors[:3]))
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=10)
    if failures:
        print(log.read_text()[-1500:])

if failures:
    sys.exit(f"[smoke] {len(failures)} check(s) failed")
print("[smoke] all checks passed")
