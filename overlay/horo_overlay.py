"""Turn an upstream Hermes WebUI release checkout into the horo-next-webui package.

    python overlay/horo_overlay.py <upstream-checkout> <expected-version>

horo-next-webui is an unofficial PyPI distribution of Hermes WebUI, the browser
front end for Hermes Agent (packaged as horo-next). Upstream ships packaging
metadata but publishes no maintained wheel, and its launcher assumes a source
checkout: from site-packages it would pipe a GitHub installer into bash and
create a virtualenv inside site-packages. This overlay changes packaging and
launch only, with three deliberate exceptions: the agent mind map (section 7),
the admin policy (section 8) and the chat-view aids (section 10).

Two kinds of step, deliberately treated differently (as in horo-next):

* Metadata steps are checked by POSTCONDITION on the resulting pyproject.toml.

* Code edits use EXACT anchors and fail if the anchor moved. Silently skipping
  one would ship a wheel that builds, uploads, and misbehaves.

Vulnerable front-end libraries are handled separately, by vendor_assets.py;
vulnerable Python floors by security_bump.py.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(sys.argv[1]).resolve()
EXPECTED_VERSION = sys.argv[2]

DIST_NAME = "horo-next-webui"
REPO = "https://github.com/iscodesnippet2/horo-next-webui"
# Upstream CI and classifiers cover 3.11–3.13. 3.14 is not vouched for.
REQUIRES_PYTHON = ">=3.11,<3.14"
# The air-gapped machines run CPython 3.12.
REQUIRED_PYTHONS = ("3.12",)

failures: list[str] = []


def fail(msg: str) -> None:
    failures.append(msg)
    print(f"[overlay] FAIL {msg}")


def ok(msg: str) -> None:
    print(f"[overlay] ok   {msg}")


def edit(path: str, old: str, new: str, count: int = 1) -> None:
    p = ROOT / path
    if not p.exists():
        return fail(f"{path}: file missing")
    text = p.read_text(encoding="utf-8")
    found = text.count(old)
    if found != count:
        return fail(f"{path}: expected {count} anchor(s), found {found}: {old.splitlines()[0][:70]!r}")
    p.write_text(text.replace(old, new), encoding="utf-8")
    ok(path)


def sub_once(path: str, pattern: str, repl: str, label: str) -> None:
    p = ROOT / path
    text = p.read_text(encoding="utf-8")
    new, n = re.subn(pattern, repl, text, count=1, flags=re.M | re.S)
    if n != 1:
        return fail(f"{path}: {label} anchor not found")
    p.write_text(new, encoding="utf-8")
    ok(f"{path}: {label}")


PP = ROOT / "pyproject.toml"

# ── 1. Distribution name and PyPI page ───────────────────────────────────
# hermes-webui on PyPI is someone else's upload (0.1.0, unmaintained). The
# command stays `hermes-webui` and state stays under ~/.hermes/webui: this IS
# Hermes WebUI, repackaged.
edit("pyproject.toml", 'name = "hermes-webui"', f'name = "{DIST_NAME}"')
sub_once("pyproject.toml", r'^description = ".*?"$',
         'description = "Unofficial PyPI distribution of Hermes WebUI"', "description")
shutil.copy(HERE.parent / "pypi" / "README.md", ROOT / "README-PYPI.md")
edit("pyproject.toml", 'readme = "README.md"', 'readme = "README-PYPI.md"')
sub_once("pyproject.toml", r'^requires-python = ".*?"$', f'requires-python = "{REQUIRES_PYTHON}"',
         "requires-python")

# Security review systems (Sonatype and others) follow Project-URL to the
# source, and read the maintainer to tell this repackaging from the original.
# PEP 639: an SPDX expression, with which a License classifier may not coexist.
edit("pyproject.toml", 'license = {text = "MIT"}', 'license = "MIT"\nlicense-files = ["LICENSE"]')
edit("pyproject.toml", 'authors = [{name = "Hermes WebUI contributors"}]',
     'authors = [{name = "Hermes WebUI contributors"}]\n'
     'maintainers = [{name = "horo-next-webui contributors"}]')
edit("pyproject.toml", '    "License :: OSI Approved :: MIT License",\n',
     '    "Operating System :: POSIX :: Linux",\n    "Operating System :: MacOS",\n')
edit("pyproject.toml",
     'Repository = "https://github.com/nesquena/hermes-webui"\n'
     'Issues = "https://github.com/nesquena/hermes-webui/issues"\n',
     f'Source = "{REPO}"\n'
     f'Issues = "{REPO}/issues"\n'
     f'Security = "{REPO}/blob/horo/SECURITY.md"\n'
     'Upstream = "https://github.com/nesquena/hermes-webui"\n')

# ── 2. Static version ────────────────────────────────────────────────────
# Upstream derives the version from git tags with setuptools-scm. Its tags are
# `vX.Y.Z` and `exp-vX.Y.Z`; the second does not parse, and a release here must
# be a pure function of (tag, overlay) anyway. The version is written statically
# and into api/_version.py, which the settings badge reads when there is no .git.
edit("pyproject.toml", 'dynamic = ["version", "dependencies"]',
     f'version = "{EXPECTED_VERSION}"\ndynamic = ["dependencies"]')
edit("pyproject.toml", 'requires = ["setuptools>=80", "setuptools-scm>=8"]', 'requires = ["setuptools>=80"]')
sub_once("pyproject.toml", r'^\[tool\.setuptools_scm\]\n[^\[]*', "", "drop [tool.setuptools_scm]")
(ROOT / "api" / "_version.py").write_text(f"__version__ = 'v{EXPECTED_VERSION}'\n", encoding="utf-8")
ok("api/_version.py")

# ── 3. Launcher: never install anything from the network ─────────────────
# Upstream's launcher, missing Hermes Agent, runs `curl <github>/install.sh |
# bash`. Installed from a wheel that is never right: the agent is the horo-next
# package, installed by the operator from the same index as this one.
edit("bootstrap.py",
     '''    info(f"Hermes Agent not found. Attempting install via {INSTALLER_URL}")
    subprocess.run(
        ["/bin/bash", "-lc", f"curl -fsSL {INSTALLER_URL} | bash"], check=True
    )''',
     '''    # horo-next-webui: never fetch and run an installer from the network.
    raise RuntimeError(
        "Hermes Agent was not found. Install it into this environment with "
        "`pip install horo-next`, or set HERMES_WEBUI_AGENT_DIR / HERMES_WEBUI_PYTHON."
    )''')

# The interpreter that installed this wheel is the one with its dependencies.
# Upstream prefers whatever `python3` is first on PATH, which from a venv
# install is often the system Python — the check then fails and falls through
# to the virtualenv below.
edit("bootstrap.py",
     '    return shutil.which("python3") or shutil.which("python") or sys.executable\n',
     '    # horo-next-webui: the interpreter this package is installed in.\n'
     '    return sys.executable\n')

# Upstream's last resort creates REPO_ROOT/.venv and pip-installs
# requirements.txt from the network. REPO_ROOT is site-packages here.
edit("bootstrap.py",
     '    venv_dir = REPO_ROOT / ".venv"\n',
     '''    # horo-next-webui: REPO_ROOT is site-packages; never create a venv or pip-install there.
    raise RuntimeError(
        f"{python_exe} cannot import both the WebUI dependencies and Hermes Agent. "
        "Install horo-next into the same environment (`pip install horo-next`), "
        "or set HERMES_WEBUI_PYTHON to an interpreter that has both."
    )
    venv_dir = REPO_ROOT / ".venv"
''')

# With horo-next installed alongside, the agent dir resolves to site-packages,
# and upstream runs the server there; its fallback relative writes would land
# in site-packages. The state dir is ours to write.
edit("bootstrap.py",
     'server_cwd = os.environ.get("HERMES_WEBUI_SERVER_CWD", "").strip() or str(agent_dir or REPO_ROOT)',
     'server_cwd = os.environ.get("HERMES_WEBUI_SERVER_CWD", "").strip() or str(state_dir)')

# Host and port on the command line. Upstream takes the port only as a bare
# positional; `--port` is what an operator types first, and argparse rejects it.
# Both spellings are kept, checked for range, and refused when they disagree.
edit("bootstrap.py",
     'def parse_args() -> argparse.Namespace:\n',
     '''def _port_arg(value: str) -> int:
    # horo-next-webui: a port is 1-65535; anything else is refused before any bind.
    try:
        port = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a port number: {value!r}") from None
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError(f"port must be 1-65535, got {port}")
    return port


def parse_args() -> argparse.Namespace:
''')
edit("bootstrap.py",
     '''    parser.add_argument("port", nargs="?", type=int, default=DEFAULT_PORT)
    parser.add_argument("--host", default=DEFAULT_HOST)
''',
     '''    parser.add_argument(
        "port", nargs="?", type=_port_arg,
        help=f"Port to listen on (default {DEFAULT_PORT}, or HERMES_WEBUI_PORT).",
    )
    parser.add_argument(
        "--port", dest="port_option", type=_port_arg, metavar="PORT",
        help="Same as the positional port.",
    )
    parser.add_argument(
        "--host", default=DEFAULT_HOST,
        help=f"Address to listen on (default {DEFAULT_HOST}, or HERMES_WEBUI_HOST); "
        "0.0.0.0 listens on every interface.",
    )
''')
edit("bootstrap.py",
     '    return parser.parse_args()\n',
     '''    args = parser.parse_args()
    if args.port is not None and args.port_option is not None and args.port != args.port_option:
        parser.error(f"two ports given: {args.port} and --port {args.port_option}")
    args.port = next((p for p in (args.port_option, args.port) if p is not None), DEFAULT_PORT)
    return args
''')

# A busy port: upstream's advice names ./start.sh and a .env inside
# site-packages, neither of which a wheel install has.
edit("bootstrap.py",
     '''                lines.append(
                    f"Try an available port instead: ./start.sh {alternative}"
                )
                lines.append(
                    f"Or set HERMES_WEBUI_PORT={alternative} in {REPO_ROOT / '.env'}."
                )''',
     '''                # horo-next-webui: advice for the installed command.
                host_arg = "" if host == DEFAULT_HOST else f" --host {host}"
                lines.append(
                    f"Choose another port, e.g. the free one: hermes-webui --port {alternative}{host_arg}"
                )
                lines.append(f"(or set HERMES_WEBUI_PORT={alternative}).")''')

# On macOS and the BSDs a wildcard bind (--host 0.0.0.0) succeeds beside a
# listener on one address, so the bind check passes a busy port and the server
# starts underneath the other service. After the bind check, a listener that
# accepts a connection where the server would answer counts as in use too, and
# takes the same path: our own WebUI is reported running, anything else refused.
edit("bootstrap.py",
     'def _url_host(host: str) -> str:\n',
     '''def _own_addresses(family: int) -> set:
    # horo-next-webui: this machine's addresses, from the standard library only:
    # the hostname's, and the source address of the default route (a UDP
    # connect sends nothing). A machine with neither gives loopback alone.
    found = set()
    try:
        found |= {info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, family)}
    except OSError:
        pass
    route_sock = socket.socket(family, socket.SOCK_DGRAM)
    try:
        route_sock.connect(("192.0.2.1" if family == socket.AF_INET else "2001:db8::1", 9))
        found.add(route_sock.getsockname()[0])
    except OSError:
        pass
    finally:
        route_sock.close()
    return found


def _answers(host: str, port: int) -> bool:
    # horo-next-webui: True when something accepts a TCP connection where the
    # server would answer: the address itself, or for a wildcard bind loopback
    # and this machine's own addresses.
    if host in ("", "0.0.0.0"):
        probes = {"127.0.0.1"} | _own_addresses(socket.AF_INET)
    elif host in ("::", "[::]"):
        probes = {"::1"} | _own_addresses(socket.AF_INET6)
    else:
        probes = {host.strip("[]")}
    for probe in sorted(probes):
        family = socket.AF_INET6 if ":" in probe else socket.AF_INET
        probe_sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            probe_sock.settimeout(0.5)
            if probe_sock.connect_ex((probe, port)) == 0:
                return True
        except OSError:
            pass
        finally:
            probe_sock.close()
    return False


def _check_nothing_answers(host: str, port: int) -> None:
    # horo-next-webui: a listener the bind check could not see.
    if not _answers(host, port):
        return
    check_host = _bind_host_for_check(host)
    alternative = next((p for p in range(port + 1, min(port + 21, 65536))
                        if _port_is_available(check_host, p) and not _answers(host, p)), None)
    host_arg = "" if host == DEFAULT_HOST else f" --host {host}"
    advice = (f"Choose another port, e.g. the free one: hermes-webui --port {alternative}{host_arg} "
              f"(or set HERMES_WEBUI_PORT={alternative}).") if alternative else \
        "No free alternative port was found nearby; choose one manually."
    raise PortInUseError(
        f"Port {port} on {host} is already in use by another service. {advice} "
        "The existing service was left untouched; no configuration was changed."
    )


def _url_host(host: str) -> str:
''')
edit("bootstrap.py",
     "        _check_port_available(args.host, args.port)\n",
     "        _check_port_available(args.host, args.port)\n        _check_nothing_answers(args.host, args.port)\n")

# The console script called main() directly, so upstream's `__main__` wrapper
# never ran and every refusal (a busy port among them) printed a traceback. It
# calls cli() now; main() keeps raising, as upstream's callers expect.
edit("bootstrap.py",
     'if __name__ == "__main__":\n',
     '''def cli() -> int:
    # horo-next-webui: the console script reports a refusal as one message, as
    # `python bootstrap.py` does, not as a traceback.
    try:
        return main()
    except Exception as exc:
        print(f"[bootstrap] ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
''')
edit("pyproject.toml", 'hermes-webui = "bootstrap:main"', 'hermes-webui = "bootstrap:cli"')

# ── 4. Every root module ships ───────────────────────────────────────────
# Upstream lists root modules by hand, and the list drifted: server.py imports
# managed_agent_startup, which is not in it, so a wheel built from upstream's
# config cannot start its own server. Derived from the tree instead.
root_modules = sorted(f.stem for f in ROOT.glob("*.py") if f.stem not in ("setup", "conftest"))
sub_once("pyproject.toml", r'^py-modules = \[.*?\]$',
         "py-modules = [" + ", ".join(f'"{m}"' for m in root_modules) + "]", "py-modules from tree")

# ── 5. .mjs is JavaScript ────────────────────────────────────────────────
# PDF.js is an ES module (.mjs), now served from the wheel instead of a CDN.
# Python's mimetypes table only knows .mjs on some platforms/versions; a
# browser refuses to import a module served with a non-JavaScript type.
edit("api/routes.py",
     '    "js": "application/javascript",\n    "html": "text/html",\n',
     '    "js": "application/javascript",\n    "mjs": "application/javascript",\n    "html": "text/html",\n')

# ── 6. No outbound traffic nobody asked for ──────────────────────────────
# The air-gapped target has no route out. Upstream checks GitHub for updates on
# every page load, and allows CDN, analytics and web-font hosts in its CSP. A
# wheel updates through pip, and nothing here loads from those hosts, so the
# check is off by default (the setting remains) and the hosts leave the policy.
# Other network features (OAuth, cloud TTS, the extension gallery) run only when
# a user invokes them, and are left as upstream's.
edit("api/config.py",
     '    "check_for_updates": True,  # check if webui/agent repos are behind upstream\n',
     '    "check_for_updates": False,  # horo-next-webui: wheels update through pip\n')
for old, new in (
    ("\"default-src 'self' https://*.cloudflareaccess.com; \"", "\"default-src 'self'; \""),
    ("\"script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://static.cloudflareinsights.com blob:; \"",
     "\"script-src 'self' 'unsafe-inline' blob:; \""),
    ("\"worker-src blob: 'self' https://cdn.jsdelivr.net; \"", "\"worker-src blob: 'self'; \""),
    ("\"style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; \"",
     "\"style-src 'self' 'unsafe-inline'; \""),
    ("\"font-src 'self' data: https://fonts.gstatic.com; \"", "\"font-src 'self' data:; \""),
    ("\"manifest-src 'self' https://*.cloudflareaccess.com; \"", "\"manifest-src 'self'; \""),
    ('f"{_CSP_CONNECT_BASE} https://cdn.jsdelivr.net{extra_connect_src}"', 'f"{_CSP_CONNECT_BASE}{extra_connect_src}"'),
):
    edit("api/helpers.py", old, new)

# ── 7. Agent mind map ─────────────────────────────────
# The one product feature added here. Its code is new files; upstream's are
# touched only to hang them on: a route, a nav entry, a panel, two tags.
MINDMAP = HERE / "mindmap"
shutil.copy(MINDMAP / "horo_overview.py", ROOT / "api" / "horo_overview.py")
shutil.copy(MINDMAP / "mindmap.js", ROOT / "static" / "mindmap.js")
shutil.copy(MINDMAP / "mindmap.css", ROOT / "static" / "mindmap.css")
# The kanban office beside the map; its art is made by office/make_sprites.py.
shutil.copy(MINDMAP / "horo_workers.py", ROOT / "api" / "horo_workers.py")
shutil.copy(MINDMAP / "office.js", ROOT / "static" / "office.js")
shutil.copy(HERE / "office" / "office-sprites.png", ROOT / "static" / "office-sprites.png")
ok("mind map files")
edit("api/routes.py",
     '    if parsed.path == "/api/session":\n        return _handle_session_get(handler, parsed)\n',
     '    if parsed.path == "/api/horo/overview":\n'
     '        from api.horo_overview import build as _horo_overview\n'
     '        return j(handler, _horo_overview(_session_attention_summary,\n'
     '                                         parse_qs(parsed.query).get("since", [""])[0], handler=handler))\n\n'
     '    if parsed.path == "/api/session":\n        return _handle_session_get(handler, parsed)\n')
# A map action on another profile's session is scoped to that one request.
edit("api/routes.py", '    """Handle all GET routes. Returns True if handled, False for 404."""\n',
     '    """Handle all GET routes. Returns True if handled, False for 404."""\n'
     '    from api.horo_overview import profile_override, requested_profile\n'
     '    if requested_profile(handler):\n'
     '        refused = profile_override(handler)\n'
     '        if refused:\n'
     '            return bad(handler, refused, 403)\n')
edit("api/routes.py", '    """Handle all POST routes. Returns True if handled, False for 404."""\n',
     '    """Handle all POST routes. Returns True if handled, False for 404."""\n'
     '    from api.horo_overview import profile_override, requested_profile\n'
     '    if requested_profile(handler):\n'
     '        refused = profile_override(handler)\n'
     '        if refused:\n'
     '            arm_connection_close_if_body_pending(handler)\n'
     '            return bad(handler, refused, 403)\n')
# Under /api/kanban, so the admin policy's kanban switch covers the office too.
edit("api/routes.py",
     '    if parsed.path.startswith("/api/kanban/"):\n        from api.kanban_bridge import handle_kanban_get\n',
     '    if parsed.path == "/api/kanban/workers":\n'
     '        from api.horo_workers import build as _horo_workers\n'
     '        _payload, _status = _horo_workers(handler)\n'
     '        return j(handler, _payload, status=_status)\n\n'
     '    if parsed.path.startswith("/api/kanban/"):\n        from api.kanban_bridge import handle_kanban_get\n')
edit("api/routes.py",
     '        for row in get_cli_sessions(all_profiles=all_profiles):\n'
     '            if row.get("session_id") == session_id:\n'
     '                return row\n'
     '        for source in _CLI_LOOKUP_FALLBACK_SOURCES:\n',
     '        from api.horo_overview import cli_row\n'
     '        row = cli_row(get_cli_sessions, session_id, all_profiles)\n'
     '        if row:\n'
     '            return row\n'
     '        for source in _CLI_LOOKUP_FALLBACK_SOURCES:\n')
# Opening a session of another profile waited for the sidebar, which the map
# has just covered, to finish reloading: about 420 ms on real data.
edit("static/sessions.js",
     "    if(typeof _setProfileSwitchListEmbargo==='function') _setProfileSwitchListEmbargo(false);\n"
     "    if(typeof renderSessionList==='function') await renderSessionList();\n",
     "    if(typeof _setProfileSwitchListEmbargo==='function') _setProfileSwitchListEmbargo(false);\n"
     "    if(typeof renderSessionList==='function') void renderSessionList();\n")
# The first transcript window, chosen on the mind map and kept per browser
# (MM_TAIL_KEY in mindmap.js); upstream's 30 otherwise.
edit("static/sessions.js", "const _INITIAL_MSG_LIMIT = 30;\n",
     "let _INITIAL_MSG_LIMIT = (() => {\n"
     "  try {\n"
     "    const n = Number(localStorage.getItem('horo-initial-messages'));\n"
     "    return [10, 20, 30, 50, 100].includes(n) ? n : 30;\n"
     "  } catch (_e) { return 30; }\n"
     "})();\n")
# A page load opens on the mind map, over whatever session it restores, unless
# ?panel= names a panel or the mind map tab is hidden.
edit("static/boot.js",
     "    }catch(e){console.warn('[boot] panel intent launch failed', e);}\n  }\n"
     "  // Apply the honored intent over whatever the restore path below settled on.\n",
     "    }catch(e){console.warn('[boot] panel intent launch failed', e);}\n  }\n"
     "  if(!pendingPanelIntent&&!(panelIntent&&panelIntent.hasParam&&panelIntent.valid)\n"
     "     &&!(typeof _getHiddenTabs==='function'&&_getHiddenTabs().includes('mindmap'))) pendingPanelIntent='mindmap';\n"
     "  // Apply the honored intent over whatever the restore path below settled on.\n")
edit("static/panels.js", "'kanban','workspaces','profiles','insights','logs','plugin'];",
     "'kanban','mindmap','workspaces','profiles','insights','logs','plugin'];")
edit("static/panels.js", "  if (nextPanel === 'kanban') await loadKanban();\n",
     "  if (prevPanel === 'mindmap' && nextPanel !== 'mindmap') hideMindmap();\n"
     "  if (nextPanel === 'kanban') await loadKanban();\n"
     "  if (nextPanel === 'mindmap') await showMindmap();\n")
_MM_ICON = ('<svg width="{s}" height="{s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="{w}" '
            'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"/>'
            '<circle cx="4" cy="6" r="2"/><circle cx="20" cy="6" r="2"/><circle cx="4" cy="18" r="2"/>'
            '<circle cx="20" cy="18" r="2"/><path d="M9.5 10.5 5.7 7.1M14.5 10.5l3.8-3.4M9.5 13.5l-3.8 3.4M14.5 13.5l3.8 3.4"/></svg>')
_MM_ATTRS = ('data-panel="mindmap" onclick="switchPanel(\'mindmap\',{fromRailClick:true})" '
             'data-tooltip="心智圖" aria-label="心智圖"')
# First in the navigation, above Chat.
sub_once("static/index.html", r'(    <button class="rail-btn nav-tab active has-tooltip" data-panel="chat"[^\n]*\n)',
         lambda m: f'    <button class="rail-btn nav-tab has-tooltip" {_MM_ATTRS}>'
                   + _MM_ICON.format(s=20, w="1.5") + "</button>\n" + m.group(1), "rail entry")
sub_once("static/index.html", r'(      <button class="nav-tab active has-tooltip has-tooltip--bottom" data-panel="chat"[^\n]*\n)',
         lambda m: f'      <button class="nav-tab has-tooltip has-tooltip--bottom" {_MM_ATTRS} data-label="心智圖">'
                   + _MM_ICON.format(s=18, w="2") + "</button>\n" + m.group(1), "mobile nav entry")
edit("static/index.html", '    <div class="panel-view" id="panelKanban">\n',
     # Empty on purpose: the map needs the room, so the desktop sidebar is hidden
     # (mindmap.css). Upstream's mobile drawer still needs a panel to show.
     '    <div class="panel-view" id="panelMindmap"><div class="panel-head"><span>心智圖</span></div></div>\n'
     '    <div class="panel-view" id="panelKanban">\n')
edit("static/index.html", '    <div id="mainKanban" class="main-view">\n',
     '    <div id="mainMindmap" class="main-view"></div>\n    <div id="mainKanban" class="main-view">\n')
edit("static/index.html", '<link rel="stylesheet" href="static/style.css?v=__WEBUI_VERSION__">\n',
     '<link rel="stylesheet" href="static/style.css?v=__WEBUI_VERSION__">\n'
     '<link rel="stylesheet" href="static/mindmap.css?v=__WEBUI_VERSION__">\n')
edit("static/index.html", '<script src="static/panels.js?v=__WEBUI_VERSION__" defer></script>\n',
     '<script src="static/mindmap.js?v=__WEBUI_VERSION__" defer></script>\n'
     '<script src="static/office.js?v=__WEBUI_VERSION__" defer></script>\n'
     '<script src="static/panels.js?v=__WEBUI_VERSION__" defer></script>\n')

# ── 8. Admin policy ──────────────────────────────────────────────────────
# A file the user cannot write ($HORO_WEBUI_POLICY, else /etc/horo/webui-policy.json)
# locks settings and tabs, and blocks feature APIs (docs/admin-policy-design.md).
# A policy is mandatory: without a usable one every API but login and /health
# answers 503. Interface governance, not a security boundary. Its code is new
# files; upstream's are touched only where settings are read and written, where
# requests are dispatched, and where the tab and composer chips decide.
POLICY = HERE / "policy"
shutil.copy(POLICY / "horo_policy.py", ROOT / "api" / "horo_policy.py")
shutil.copy(POLICY / "horo_policy.js", ROOT / "static" / "horo_policy.js")
shutil.copy(POLICY / "horo_policy.css", ROOT / "static" / "horo_policy.css")
ok("admin policy files")
# C1–C5: every reader of load_settings sees the policy; nothing upstream writes
# to settings.json ever does. save_settings and the startup rewrite read the
# user's own values, or the policy's would be persisted.
edit("api/config.py", "def load_settings() -> dict:\n", "def _horo_upstream_load_settings() -> dict:\n")
edit("api/config.py", "def save_settings(settings: dict) -> dict:\n",
     "def _horo_upstream_save_settings(settings: dict) -> dict:\n")
edit("api/config.py",
     "    persisted_speech_keys = _extract_persisted_speech_keys(raw_settings)\n    current = load_settings()\n",
     "    persisted_speech_keys = _extract_persisted_speech_keys(raw_settings)\n"
     "    current = _horo_upstream_load_settings()  # horo-next-webui: never persist policy values\n")
edit("api/config.py", "_startup_settings = load_settings()\n",
     "_startup_settings = _horo_upstream_load_settings()  # horo-next-webui: rewritten to disk below\n")
_config = ROOT / "api" / "config.py"
_config.write_text(_config.read_text(encoding="utf-8") + """

# horo-next-webui: the admin policy (api/horo_policy.py) over every reader and
# writer of settings. Modules importing load_settings/save_settings from here
# get these: every one imports after this module has finished executing.
from api import horo_policy as _horo_policy  # noqa: E402

_horo_policy.configure(allowed=_SETTINGS_ALLOWED_KEYS, defaults=_SETTINGS_DEFAULTS, bools=_SETTINGS_BOOL_KEYS,
                       enums=_SETTINGS_ENUM_VALUES, ints=_SETTINGS_INT_RANGES, floats=_SETTINGS_FLOAT_RANGES)
load_settings = _horo_policy.wrap_load(_horo_upstream_load_settings)
save_settings = _horo_policy.wrap_save(_horo_upstream_save_settings, _horo_upstream_load_settings)
""", encoding="utf-8")
ok("api/config.py: policy wraps load_settings and save_settings")
# R1: what is locked, for the page to show. Not from load_settings: save_settings
# writes back every key it loaded.
edit("api/routes.py",
     '        settings = load_settings()\n        settings["persisted_speech_keys"] = persisted_speech_settings_keys()\n',
     '        settings = load_settings()\n        settings["persisted_speech_keys"] = persisted_speech_settings_keys()\n'
     '        from api.horo_policy import client_view as _horo_policy_view\n'
     '        settings["horo_policy"] = _horo_policy_view()\n')
# S1–S2: after authentication, before any handler, for every method: 503 without
# a usable policy, 403 for a blocked feature. A refused write may leave its body
# unread; the connection is closed so it cannot poison the next request.
for _old in ("            if not check_auth_or_close(self, parsed): return\n            result = handle_get(self, parsed)\n",
             "            if not _is_csp_report_post and not check_auth_or_close(self, parsed): return\n"
             "            result = route_func(self, parsed)\n"):
    _call = _old.splitlines(keepends=True)[-1]
    edit("server.py", _old, _old.removesuffix(_call)
         + "            from api.horo_policy import refusal as _horo_refusal\n"
           "            _horo_refused = _horo_refusal(parsed.path)\n"
           "            if _horo_refused:\n"
           "                from api.helpers import arm_connection_close_if_body_pending\n"
           "                arm_connection_close_if_body_pending(self)\n"
           "                return j(self, _horo_refused[1], status=_horo_refused[0])\n"
         + _call)
# T1: chat and settings stay visible unless the policy hides settings. The
# user's own hidden_tabs still cannot: upstream drops settings from it on save.
edit("static/panels.js",
     "    if(!panel||_ALWAYS_VISIBLE_TABS.has(panel)) return;\n    if(out.indexOf(panel)===-1) out.push(panel);\n",
     "    if(!panel||_horoAlwaysVisible(panel)) return;\n    if(out.indexOf(panel)===-1) out.push(panel);\n")
edit("static/panels.js", "    if(_ALWAYS_VISIBLE_TABS.has(panel)) shouldHide=false;\n",
     "    if(_horoAlwaysVisible(panel)) shouldHide=false;\n")
# A hidden panel has no other way in: the rail, the keyboard shortcut, ?panel=,
# the quota chip and toggleSettings all go through switchPanel.
edit("static/panels.js",
     "async function switchPanel(name, opts = {}) {\n  const nextPanel = name || 'chat';\n",
     "async function switchPanel(name, opts = {}) {\n"
     "  if (_horoPolicyRefusesPanel(name || 'chat')) return false;  // horo-next-webui: admin policy\n"
     "  const nextPanel = name || 'chat';\n")
# T2: the first paint comes before /api/settings: the cached policy's tabs too.
edit("static/index.html", "var p=h?clean(JSON.parse(h)):[];",
     "var p=h?clean(JSON.parse(h)):[];try{var hp=JSON.parse(localStorage.getItem('horo-policy')||'null');"
     "if(hp&&Array.isArray(hp.hide_tabs))hp.hide_tabs.forEach(function(id){if(id!=='chat'&&p.indexOf(id)===-1)p.push(id);});}catch(e){}")
# P1–P4: a locked chip does nothing, and says why.
edit("static/panels.js", "function _toggleTabVisibilityChip(panel){\n",
     "function _toggleTabVisibilityChip(panel){\n  if(_horoPolicyLocked('tab',panel))return;\n")
edit("static/panels.js", "function _toggleComposerControlChip(key){\n",
     "function _toggleComposerControlChip(key){\n  if(_horoPolicyLocked('setting',key))return;\n")
_LOCK = "{chip.classList.add('chip-locked');chip.setAttribute('aria-disabled','true');chip.title='由管理員設定';}"
edit("static/panels.js",
     "    chip.onclick=function(){\n      if(Date.now()<_tabVisibilityDragSuppressUntil)return;\n"
     "      _toggleTabVisibilityChip(panel);\n",
     f"    if(_horoPolicyLocked('tab',panel)){_LOCK}\n"
     "    chip.onclick=function(){\n      if(Date.now()<_tabVisibilityDragSuppressUntil)return;\n"
     "      _toggleTabVisibilityChip(panel);\n")
edit("static/panels.js",
     "    chip.onclick=function(){if(Date.now()<_composerControlDragSuppressUntil)return;_toggleComposerControlChip(def.key);};\n",
     f"    if(_horoPolicyLocked('setting',def.key)){_LOCK}\n"
     "    chip.onclick=function(){if(Date.now()<_composerControlDragSuppressUntil)return;_toggleComposerControlChip(def.key);};\n",
     count=2)
# P5: not deferred, so its fetch hook is in place before any deferred script asks.
edit("static/index.html", '<link rel="stylesheet" href="static/mindmap.css?v=__WEBUI_VERSION__">\n',
     '<link rel="stylesheet" href="static/mindmap.css?v=__WEBUI_VERSION__">\n'
     '<link rel="stylesheet" href="static/horo_policy.css?v=__WEBUI_VERSION__">\n'
     '<script src="static/horo_policy.js?v=__WEBUI_VERSION__"></script>\n')

# K1–K5: slash commands (allow_commands). The server refuses what has an
# endpoint of its own; send() refuses the rest before anything runs or reaches
# the agent, and the dropdown and /help leave blocked commands out.
edit("api/routes.py",
     '    if not _guard_request_session_visibility(handler, parsed, body=body, method="POST"):\n'
     '        if diag:\n            diag.finish()\n        return True\n',
     '    if not _guard_request_session_visibility(handler, parsed, body=body, method="POST"):\n'
     '        if diag:\n            diag.finish()\n        return True\n'
     '    from api.horo_policy import command_refusal as _horo_command_refusal\n'
     '    _horo_refused = _horo_command_refusal(parsed.path, body)\n'
     '    if _horo_refused:\n'
     '        if diag:\n            diag.finish()\n'
     '        return j(handler, _horo_refused[1], status=_horo_refused[0])\n')
edit("static/commands.js", "function getMatchingCommands(prefix){\n",
     "// horo-next-webui: the admin policy leaves blocked commands out.\n"
     "function getMatchingCommands(prefix){\n"
     "  return _horoUpstreamGetMatchingCommands(prefix).filter(c=>_horoCommandAllowed(c.name,c.source));\n"
     "}\n"
     "function _horoUpstreamGetMatchingCommands(prefix){\n")
edit("static/commands.js", "  const lines=COMMANDS.map(c=>{\n",
     "  const lines=COMMANDS.filter(c=>_horoCommandAllowed(c.name,'builtin')).map(c=>{\n")
edit("static/messages.js",
     "  const _failedSendFilesSnapshot=Array.isArray(S.pendingFiles)?[...S.pendingFiles]:[];\n",
     "  const _failedSendFilesSnapshot=Array.isArray(S.pendingFiles)?[...S.pendingFiles]:[];\n"
     "  // horo-next-webui: a command the admin policy blocks stops here, busy or not.\n"
     "  if(text.startsWith('/')&&!literalSlash&&await _horoRefuseBlockedCommand(text))return;\n")
ok("admin policy: slash commands")

# ── 9. Tell the agent how to show files ──────────────────────────────────
# The WebUI renders MEDIA:/absolute/path as an inline preview, but nothing tells
# the model so: it builds the agent with platform="webui", and hermes-agent
# dropped its "webui" platform hint on 2026-08-29 (ccc367dce0), so horo-next
# 0.21.5 and later have none. Without it the model pastes paths or writes
# ![alt](/path), which the WebUI does not serve. The hint goes in the WebUI's
# own per-turn prompt and describes this renderer (static/ui.js
# _inlineMediaHtmlForRef): HTML runs in a sandboxed srcdoc iframe, so relative
# assets never load; remote images fall outside img-src and become links. It is
# fixed text, so the shared prompt prefix stays cacheable.
_MEDIA_PROMPT = '''
_HORO_MEDIA_PROMPT = """
WebUI file display (horo-next-webui):
- To show the user a file you made or found, put MEDIA:/absolute/path/to/file on its own line in your reply. The path must be absolute and on this machine; write the file first, then reference it.
- Images, SVG, HTML, PDF, audio, video, CSV, .diff/.patch and .excalidraw files render inline; any other file appears as a download link.
- HTML renders in a sandboxed frame from the file's text alone: make it self-contained (inline CSS and JavaScript, images as data: URIs). Relative links to other files will not load.
- Do not use Markdown image or link syntax such as ![alt](/path) for local files, and do not paste a file's contents when the user asked to see the file.
- Remote images are not loaded in this WebUI; save a local copy and use MEDIA: with its path.
- Hermes configuration and secret files (.env, auth.json, config files) are refused; never reference them.
""".strip()


def _webui_ephemeral_system_prompt('''
edit("api/streaming.py", "\n\ndef _webui_ephemeral_system_prompt(", _MEDIA_PROMPT)
edit("api/streaming.py", "    parts.append(_WEBUI_PROGRESS_PROMPT)\n",
     "    parts.append(_WEBUI_PROGRESS_PROMPT)\n    parts.append(_HORO_MEDIA_PROMPT)  # horo-next-webui\n")

# ── 10. Chat view: composer expand and message rail ──────────────────────
# Two aids in new files (chat/horo_chat.js, .css); upstream gets two tags. The
# script reaches upstream by name only — the names checked below — so a rename
# upstream stops the build instead of leaving a dead button.
CHAT = HERE / "chat"
shutil.copy(CHAT / "horo_chat.js", ROOT / "static" / "horo_chat.js")
shutil.copy(CHAT / "horo_chat.css", ROOT / "static" / "horo_chat.css")
ok("chat view files")
edit("static/index.html", '<script src="static/horo_policy.js?v=__WEBUI_VERSION__"></script>\n',
     '<script src="static/horo_policy.js?v=__WEBUI_VERSION__"></script>\n'
     '<link rel="stylesheet" href="static/horo_chat.css?v=__WEBUI_VERSION__">\n')
edit("static/index.html", '<script src="static/outline.js?v=__WEBUI_VERSION__" defer></script>\n',
     '<script src="static/outline.js?v=__WEBUI_VERSION__" defer></script>\n'
     '<script src="static/horo_chat.js?v=__WEBUI_VERSION__" defer></script>\n')

# ── 11. Chat view: long transcripts ──────────────────────────────────────
# Every render rebuilds all rows and lays them all out. chat/horo_rows.js has the
# browser skip messages off screen at the height measured before the rebuild. The
# second call comes after the HTML cache snapshot, which must not carry its styles.
shutil.copy(CHAT / "horo_rows.js", ROOT / "static" / "horo_rows.js")
edit("static/index.html", '<script src="static/horo_chat.js?v=__WEBUI_VERSION__" defer></script>\n',
     '<script src="static/horo_chat.js?v=__WEBUI_VERSION__" defer></script>\n'
     '<script src="static/horo_rows.js?v=__WEBUI_VERSION__" defer></script>\n')
edit("static/ui.js",
     "  if(typeof _rememberRenderedUserRowIntrinsicHeights==='function') _rememberRenderedUserRowIntrinsicHeights();\n",
     "  if(typeof _rememberRenderedUserRowIntrinsicHeights==='function') _rememberRenderedUserRowIntrinsicHeights();\n"
     "  if(typeof _horoRememberRows==='function') _horoRememberRows(inner);\n")
edit("static/ui.js",
     "  if(sid&&!INFLIGHT[sid]&&!hasTransientTranscriptUi){ cacheHtml=inner.innerHTML; }\n",
     "  if(sid&&!INFLIGHT[sid]&&!hasTransientTranscriptUi){ cacheHtml=inner.innerHTML; }\n"
     "  if(typeof _horoSkipRows==='function') _horoSkipRows(inner);\n")

# ── Hermes Agent's current SessionDB ─────────────────────────────────────
# Upstream decides a SessionDB is open by its sqlite `_conn`. horo-next 1.0's
# SessionDB is a facade over the persistence store with no `_conn` (its
# __getattr__ raises), so every handle reads as closed: on a reused agent the
# WebUI closes the handle the agent's persistence is bound to and the next turn
# fails with "persistence handle used after close". The facade keeps `_closed`.
edit("api/streaming.py",
     '    if session_db is None:\n'
     '        return False\n'
     '    return getattr(session_db, "_conn", None) is not None\n',
     '    if session_db is None:\n'
     '        return False\n'
     '    try:  # horo-next-webui: horo-next 1.0 SessionDB has `_closed`, not `_conn`\n'
     '        return not object.__getattribute__(session_db, "_closed")\n'
     '    except AttributeError:\n'
     '        return getattr(session_db, "_conn", None) is not None\n')

# ── The Agent installed beside this package ──────────────────────────────
# Installed as `pip install horo-next horo-next-webui`, the Agent is importable
# from this interpreter. Upstream first probes directories (~/.hermes/hermes-agent
# and siblings), so a machine that also has a source checkout there runs the
# WebUI against that one instead. An explicit HERMES_WEBUI_AGENT_DIR still wins.
edit("api/startup.py",
     '        return _AgentDiscovery(explicit_candidate.resolve())\n\n'
     '    authoritative_candidates = [\n',
     '        return _AgentDiscovery(explicit_candidate.resolve())\n\n'
     '    if not explicit:  # horo-next-webui: the Agent beside this package first\n'
     '        found = python_finder(sys.executable)\n'
     '        if found:\n'
     '            return _AgentDiscovery(found, sys.executable)\n\n'
     '    authoritative_candidates = [\n')

# ── Postconditions ───────────────────────────────────────────────────────
try:
    from packaging.requirements import Requirement
    from packaging.specifiers import SpecifierSet
except ImportError:
    sys.exit("[overlay] needs `packaging` installed")

meta = tomllib.loads(PP.read_text(encoding="utf-8"))
project = meta["project"]
if project.get("name") != DIST_NAME:
    fail(f"name is {project.get('name')!r}")
if "Unofficial" not in project.get("description", ""):
    fail(f"description does not say it is unofficial: {project.get('description')!r}")
if project.get("urls", {}).get("Source") != REPO:
    fail(f"Source URL is not this repository: {project.get('urls')}")
if project.get("license") != "MIT":
    fail(f"license is not the SPDX expression MIT: {project.get('license')!r}")
if any(c.startswith("License ::") for c in project.get("classifiers", [])):
    fail("a License classifier remains beside the SPDX expression")
if project.get("version") != EXPECTED_VERSION:
    fail(f"version {project.get('version')!r} != expected {EXPECTED_VERSION!r}")
if "tool" in meta and "setuptools_scm" in meta["tool"]:
    fail("[tool.setuptools_scm] still present")
if project.get("scripts", {}).get("hermes-webui") != "bootstrap:cli":
    fail(f"console script changed upstream: {project.get('scripts')}")

reqs = [ln.strip() for ln in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.lstrip().startswith("#")]
url_left = [r for r in reqs if Requirement(r).url]
if url_left:
    fail(f"URL dependencies in requirements.txt: {url_left}")

spec = SpecifierSet(project["requires-python"])
supported = [f"3.{m}" for m in range(11, 20) if spec.contains(f"3.{m}")]
for required in REQUIRED_PYTHONS:
    if required not in supported:
        fail(f"Python {required} is not supported ({spec}) — the air-gapped target cannot install it")
print(f"[overlay] supported Python: {', '.join(supported)}")

declared = set(meta["tool"]["setuptools"].get("py-modules", []))
for f in ROOT.glob("*.py"):
    for mod in re.findall(r"^\s*(?:from|import) (\w+)", f.read_text(encoding="utf-8"), re.M):
        if (ROOT / f"{mod}.py").exists() and mod not in declared:
            fail(f"{f.name} imports root module {mod!r}, which the wheel would not ship")

# The policy must see every settings read and stay out of every write. A new
# call inside config.py runs on one side of the wrap or the other: decide which.
config_code = "\n".join(ln.split("#", 1)[0] for ln in (ROOT / "api" / "config.py").read_text(encoding="utf-8").splitlines())
for name in ("load_settings", "save_settings"):
    calls = re.findall(rf"(?<![\w.`]){name}\(", config_code)
    if calls:
        fail(f"api/config.py calls {name}() itself ({len(calls)}x): decide which side of the policy it is on")
# Every command the page runs must be one allow_commands can name, or an
# admin could never allow it (it is refused either way while it is not).
sys.path.insert(0, str(POLICY))
import horo_policy as _hp  # noqa: E402
_commands_js = (ROOT / "static" / "commands.js").read_text(encoding="utf-8")
_page_commands = set(re.findall(r"^\s*\{name:'([\w-]+)'", _commands_js.split("const COMMANDS=[", 1)[1].split("];", 1)[0], re.M))
_page_commands |= set(re.findall(r"'([\w-]+)'", _commands_js.split("_WEBUI_DISPATCHABLE_AGENT_COMMANDS = new Set([", 1)[1].split("]);", 1)[0]))
_unnamed = sorted(c for c in _page_commands if c not in _hp.COMMANDS and c not in _hp.COMMAND_ALIASES)
if len(_page_commands) < 30 or _unnamed:
    fail(f"slash commands the admin policy cannot name: {_unnamed or 'none found'}; add them to policy/horo_policy.py COMMANDS")
for path, marker in (("server.py", "_horo_refusal(parsed.path)"), ("api/routes.py", 'settings["horo_policy"]'),
                     ("api/routes.py", "_horo_command_refusal(parsed.path, body)"),
                     ("static/messages.js", "_horoRefuseBlockedCommand(text)")):
    if marker not in (ROOT / path).read_text(encoding="utf-8"):
        fail(f"{path}: admin policy hook missing")

# What horo_chat.js calls or reads by name, and the markup it hangs on.
_CHAT_NEEDS = {
    "static/ui.js": ("const S=", "function renderMessages(", "function _getVisibleMessagesWithIdx(",
                     "async function jumpToTurnQuestion(questionRawIdx, assistantRawIdx)", "function msgContent(",
                     "function _rowCurrentRawIdx(", "function _repinMessagesAfterComposerResize(",
                     "function _stripWorkspaceDisplayPrefix(", "function _stripAttachedFilesMarkerForDisplay(",
                     "row.id=_userMessageDomId(rawIdx);", "row.dataset.msgIdx=rawIdx;"),
    "static/messages.js": ("function autoResize(){", "el.style.height=Math.min(el.scrollHeight,200)+'px';"),
    "static/sessions.js": ("let _messagesTruncated = false;", "async function _ensureAllMessagesLoaded() {"),
    "static/index.html": ('<div class="messages-shell">', '<div class="messages" id="messages">',
                          '<div class="messages-inner" id="msgInner"></div>', '<div class="composer-box" id="composerBox">',
                          '<textarea id="msg" '),
}
for path, needles in _CHAT_NEEDS.items():
    text = (ROOT / path).read_text(encoding="utf-8")
    for needle in needles:
        if needle not in text:
            fail(f"{path}: horo_chat.js relies on {needle!r}, which is gone")

if "parts.append(_HORO_MEDIA_PROMPT)" not in (ROOT / "api" / "streaming.py").read_text(encoding="utf-8"):
    fail("api/streaming.py: the MEDIA hint is not in the per-turn prompt")

for path, marker in (("api/streaming.py", 'object.__getattribute__(session_db, "_closed")'),
                     ("api/startup.py", "found = python_finder(sys.executable)")):
    if marker not in (ROOT / path).read_text(encoding="utf-8"):
        fail(f"{path}: horo-next 1.0 compatibility edit missing")

boot = (ROOT / "bootstrap.py").read_text(encoding="utf-8")
if "curl -fsSL" in boot:
    fail("bootstrap.py still runs a network installer")

if failures:
    sys.exit(f"[overlay] {len(failures)} step(s) failed — not building")

(ROOT / "horo-build.json").write_text(
    json.dumps({"version": EXPECTED_VERSION, "pythons": supported}) + "\n", encoding="utf-8")
print("[overlay] done")
