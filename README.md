# horo-next-webui

An unofficial PyPI distribution of [Hermes WebUI](https://github.com/nesquena/hermes-webui).
Not affiliated with, endorsed by, or sponsored by its authors or Nous Research.

Upstream's packaging metadata builds a wheel that cannot start its server
(`managed_agent_startup` is not packaged), loads four front-end libraries from
a CDN, and ships some with known advisories. This repository rebuilds each
upstream release as a wheel that installs with `pip`, works offline, and
carries no known advisory.

```bash
pip install horo-next horo-next-webui
hermes-webui
```

Companion to [horo-next](https://github.com/iscodesnippet2/horo-next) (Hermes Agent),
and built the same way.

## How this repository is laid out

This is a fork of `nesquena/hermes-webui`, but **upstream code is never
committed here**. The default branch, `horo`, holds only the tooling:

| Path | What it does |
|---|---|
| `overlay/horo_overlay.py` | Packaging, metadata, launcher and outbound-traffic changes applied to an upstream checkout; hangs the mind map on upstream's panels and the admin policy on its settings and dispatch |
| `overlay/mindmap/` | The agent mind map: `/api/horo/overview` read model, panel script and styles; the kanban office (`/api/kanban/workers`, `office.js`) |
| `overlay/office/` | The kanban office's art, the script that makes it from Pixel Agents', and its notice |
| `overlay/policy/` | The admin policy: loading and enforcement (`horo_policy.py`), locked chips and the no-policy page |
| `overlay/chat/` | Chat-view aids: the composer expand button and the user-message rail |
| `overlay/security_bump.py` | Raises Python dependency floors that admit a vulnerable version |
| `overlay/vendor_assets.py` | Self-hosts every front-end library at its lowest advisory-free release; rebuilds Mermaid from a lockfile |
| `overlay/mermaid/` | The Mermaid build: entry point, `package.json`, committed `package-lock.json` |
| `overlay/cooldown.py` | The 14-day cooldown on third-party releases |
| `overlay/sonatype.py` | Sonatype Guide client, shared by every step that consults it |
| `overlay/sbom.py` | CycloneDX 1.5 SBOM and third-party notices; embeds the SBOM in the wheel (PEP 770) |
| `overlay/audit_shipped.py` | Checks every SBOM component against OSV **and Sonatype**; needs the `SONATYPE_GUIDE_TOKEN` secret |
| `overlay/source_dist.py` | Adds `horo/` and a MANIFEST to the tree for the sdist; checks the sdist holds what the wheel installs, nothing third-party beyond it, and builds the same wheel offline |
| `overlay/DEVELOPING.md` | Shipped in the sdist: developing on an air-gapped machine |
| `overlay/verify_release.py` | Checks the wheel, SBOM, notices, hashes and audit against each other |
| `overlay/verify_wheel.py` | Installs the wheel into a clean venv, starts the server, fetches every vendored asset |
| `overlay/browser_smoke.py` | Runs upstream's Mermaid, KaTeX, PDF.js, Prism and xterm render paths in Chromium from the installed wheel, offline |
| `overlay/policy_fixture.py` | Starts the installed server under a test policy for the two checks above |
| `overlay/tests/` | Gate tests against fake services, and mutation tests on real release files |
| `overlay/sonatype_lookup.py` | Lists Sonatype's findings for every version of a package (via the `sonatype-lookup` workflow), to pick a replacement |
| `.github/workflows/rescan.yml` | Re-audits the latest release when run by hand; opens an issue on a new advisory |
| `airgap/probe.py` | Run on an air-gapped machine: which dependencies the mirror serves |
| `pypi/README.md` | The project page shown on PyPI |
| `.github/workflows/release.yml` | Tag → overlay → floors → front end → SBOM → sdist → wheel → audit → verify → TestPyPI → PyPI |

Security policy: [SECURITY.md](SECURITY.md). For a reviewer: [docs/security-review.md](docs/security-review.md).

`master` mirrors upstream and is not used by the release workflow.

## Principles

**Packaging and launch, plus three features.** Product behaviour is upstream's,
with three exceptions: the agent mind map, new files under `overlay/mindmap/` hung
on a handful of exact anchors; the admin policy (`overlay/policy/`), which
locks upstream's own settings and tabs and blocks feature APIs, and without
which the WebUI refuses to serve; and two chat-view aids (`overlay/chat/`), a
composer expand button and a message rail, hung on two tags. The launcher
is changed because, installed from a wheel, upstream's would pipe a GitHub
installer into bash or create a virtualenv inside site-packages; it also takes
`--host` and `--port`, and refuses a port another service holds, naming a free
one (on macOS a wildcard bind would otherwise start beside it). The one
runtime default changed is the automatic GitHub update check, now off; the CSP
no longer names CDN, analytics or font hosts.

**Fail closed.** Code edits use exact anchors and stop the build if upstream
moved them. A library with no advisory-free release in its allowed line, a
fix still inside the cooldown, a CDN URL left in the front end, an advisory in
the resolved set, or a component a database did not answer for holds the
release.

**Smallest clean change.** A vulnerable library moves to the lowest release
that has no advisory, within its semver line, so no API breaks; KaTeX, Mermaid
and PDF.js cross one by an explicit allowlist (`ALLOW_BREAKING`). Python floors
are raised the same way; transitive Python dependencies get no floor, but the
resolved set is audited.

**Fourteen days, no exceptions.** Nothing younger than 14 days ships. When the
only fix for an advisory is inside the cooldown, the release waits for it.

**The sdist is the wheel's source.** Each release ships the overlaid tree as an
sdist, with upstream's tests, so an air-gapped machine can keep developing on
it; new upstream code reaches that machine only as a new release here. A
release holds unless every file the wheel installs is in the sdist byte for
byte, the sdist carries no script, lockfile or remote page the audit did not
cover, and it builds the same wheel with no network and no build isolation.

**Verify by installing, not by building.** Upstream's own wheel builds and
uploads cleanly and cannot start. Every release is installed into a clean venv
on each supported Python and its server is started and fetched.

**Zero known advisories, in OSV and Sonatype.** The enterprise mirror is
guarded by Sonatype, so every shipped component is checked against both, and
any finding — or a Sonatype check that could not run — holds the release.
Sonatype Guide credits are limited, so only a run that publishes consults
Sonatype: to choose versions, and once more for every shipped component after
the wheel has passed everything else, just before TestPyPI. A run without
`publish` chooses and audits by OSV alone.
Sonatype's public API (Sonatype Guide) serves a subset of its commercial data;
a clean result narrows the gap with the mirror, it cannot close it.

**A clean audit is a snapshot.** It holds on the day of the build. The rescan
workflow, run by hand (Sonatype Guide credits are limited, so it is not
scheduled), checks the latest release again and opens an issue on a new advisory;
the fix is the same code rebuilt as `.postN` on the version it fixes.

## Agent mind map

A panel showing, across every profile, the sessions a person is part of (the
source allowlist in `overlay/mindmap/horo_overview.py`; cron and kanban are out)
from the last 7 days: which run, which wait for you, what changed since you
looked. A profile with nothing active in the chosen time range is left off. The page opens on the map, over whatever session upstream restores, unless
`?panel=` names another panel or its tab is hidden. A login bound to one profile, or a server isolated to one, sees only that
profile's sessions. Selecting a card uses only the overview, so it loads no transcript and
leaves the active profile alone. Requests for another profile go through `X-Horo-Profile`, a
per-request override checked after authentication that refuses what
`/api/profile/switch` refuses. Ctrl/Cmd-click, Enter or a double click
lays upstream's chat view over the map as a full-screen workspace, which does
switch the active profile; the close button or Esc comes back without repainting
the map, and keeps the card selected. With a card selected, the arrow keys move
the selection, Enter opens the workspace and Esc lets go. Double-clicking a card
opens its workspace too. Clicking the left half of the centre node makes the
time range longer, the right half shorter; the range is
kept per browser, so a reload shows the last one chosen. The centre stays a little above the
middle of the view whatever the size of the tree or the scroll, and stays when
the range has nothing in it.

「精簡」 shows one line a card, about three times as many at once, with the
selected card in full; the choice is kept in the browser. `/` goes to the search,
which looks through titles, progress, blockers and profile names of everything
from the last 7 days, whatever the time range; Enter moves to its first card and
Esc clears it.
Double-clicking a
profile (or Enter on it) starts a session there with upstream's New Chat, in that
profile's last workspace, and opens it as the workspace; an empty one the map
started before is reused. Its card appears once it has a message, and is
selected when the workspace closes. Clicking the workspace's title renames the
session with upstream's rename, as a double click on the chat's title bar does;
a session the WebUI holds read-only opens no editor.

Beside the map, the kanban office shows whether each kanban worker is busy: every
assignee of the active board, and every profile, is a pixel character with a desk
(`/api/kanban/workers`, `overlay/mindmap/horo_workers.py`, polled every 10 s). A
worker with a running task and recent activity types at its desk; one whose
running task has shown no activity for 10 minutes sits still under "…"; one with
only blocked tasks turns round under "!"; the rest wander the lounge. A list under
the picture says the same in words, with the task titles and the queue. A board
that cannot be read shows an error, never an idle office. The office is gone when
the kanban tab is hidden or the admin policy blocks kanban, as its API sits under
`/api/kanban`. Its art, `office-sprites.png`, is made from Pixel Agents' (MIT) by
`overlay/office/make_sprites.py`; see `overlay/office/NOTICE`.

A card's profile is the one whose `state.db` holds the session, and the
workspace opens in that profile or not at all: if the WebUI has the session
filed under another profile, opening fails and names both. Every tab of a WebUI
shares one profile cookie, so another tab switching profile cannot be trusted
to show in this one: opening a card asks the server which profile is active and
switches for real, and coming back to a tab with a workspace open switches back
to the workspace's profile. Two WebUI servers on one host share the cookie too;
give each its own `HERMES_WEBUI_PROFILE_COOKIE_NAME`.

A workspace shows the last messages of the session, like the chat view; older
ones load as you scroll up. How many is set on the map (10 to 100, 30 by
default), kept per browser, and applies to the chat view too. Only the first
open of a CLI session waits to copy it out of `state.db`; later opens show the
WebUI's copy at once and bring it up to date in the background, reloading only
if the CLI added messages.

A card's goal is the session's title, which a person can edit; edits live in
`horo_goals.json` in the WebUI state directory, so `state.db` stays read-only and
read-only sessions work too. Progress is the last prompt with substance: messages
Hermes stores as `user` and bare acknowledgements are skipped. No model is involved.

## Admin policy

**A policy is required.** Without a usable one, every API except `/health`,
`/login` and `/api/auth/*` answers 503, and the page says which file and why.
The WebUI still starts, and recovers by itself once the file is fixed: no restart.

The WebUI reads `$HORO_WEBUI_POLICY`, or `/etc/horo/webui-policy.json` when that is
not set. The variable may name a shared folder, so one file can serve every
machine. An admin who wants to restrict nothing still installs `{"version": 1}`.

```json
{
  "version": 1,
  "settings": {"hide_composer_yolo": true, "hide_composer_toolsets": true, "check_for_updates": false},
  "hide_tabs": ["insights", "settings"],
  "block_features": ["kanban", "terminal"],
  "allow_commands": ["help", "new", "model", "skills"]
}
```

| Key | Meaning |
|---|---|
| `version` | Required; only `1` |
| `settings` | Forced values for upstream's own settings (`hide_composer_*`, `check_for_updates`, …), by upstream's names and checked against upstream's types. Every reader of settings sees them, the server included; none is ever written to the user's `settings.json`, and the user cannot change them. Not `hidden_tabs`, `tab_order` or the password |
| `hide_tabs` | Tabs hidden on top of the user's own choice: `mindmap` `memory` `tasks` `kanban` `workspaces` `profiles` `insights` `logs` `todos` `settings`. Never `chat` or `skills`. Only the policy can hide `settings`; a hidden panel has no other way in (shortcut, `?panel=`, buttons) |
| `block_features` | APIs answering 403, and their tab hidden: `kanban` `tasks` `memory` `insights` `logs` `terminal` `mcp` `extensions` (the path prefixes are in `overlay/policy/horo_policy.py`). Only features the chat, sessions, workspaces and the mind map do not use (blocking `kanban` removes the map's kanban office); each is tested blocked, all at once, in the browser smoke test |
| `allow_commands` | Slash commands the user may run. **Absent: every command works**, as upstream ships it. Present: only those listed, plus `/help` which always works; every other command, including ones a later upstream adds, shows "此指令已被管理員停用" instead of running or reaching the agent, and leaves the dropdown. Canonical names only (`compress`, not `compact`). `skills` covers `/skills`, `/use`, every `/<skill>` and skill bundle; `plugins` covers every plugin command |

The file is refused — and the WebUI with it — when it is missing, unreadable
(a share that went away), not valid JSON, names an unknown key, setting, tab or
feature, has a value of the wrong type, or **when the user running the WebUI owns
it or can write it or its folder**. Root ownership is not required (a share may
squash root). Nothing falls back to a policy read before. The file is re-read
when it changes; ownership and write access are checked on every request.

Slash commands are refused by the server where the command has an endpoint of
its own (`/api/commands/exec`, `/api/btw`, `/api/goal`, MoA, bundles, retry,
compress), and YOLO cannot be turned on (`/api/session/yolo`, the approval
card's skip-all). The others — `/model`, `/workspace`, `/undo`, `/branch`,
`/steer` and the like — share their API with the rest of the page, so only the
page refuses them. A policy that forces `hide_composer_yolo: true` blocks `/yolo`
too. The full list: [docs/admin-policy-design.md](docs/admin-policy-design.md) §12.

In the settings panel a locked chip is dashed, marked 🔒 and does nothing.
Other locked settings (checkboxes) show no lock in v1: the server keeps its value,
and the control springs back after saving.

**Interface governance, not a security boundary.** The WebUI runs as the user,
who controls its process, environment and packages, and can run another copy
without this overlay. What must really be enforced — dangerous tools, YOLO
approval, outbound traffic — belongs outside the WebUI: OS permissions, a
sandbox, network rules, agent configuration the admin controls. Hiding a WebUI
button leaves the `horo` / `hermes` CLI able to do the same. One policy applies
to every WebUI that reads it; there is no per-user or per-group policy, and
which settings a user may still change is not yet configurable beyond hiding the
settings panel. The design and its decisions: [docs/admin-policy-design.md](docs/admin-policy-design.md).

## Chat view aids

**Composer expand.** A button at the composer's top right (or Alt+Shift+E in
the composer) switches the message box between upstream's auto-sized height and
a tall one: about half the window, less on a phone. While tall, typing, pasting
or sending does not shrink it; switching back hands the height to upstream's
auto-sizing again. The button's icon, `aria-expanded`, label and tooltip follow
the state. It is not remembered across reloads.

**Message rail.** Beside the transcript, one tick per message a person sent
(the agent's replies, tool output and wake-ups have none). Hover or focus shows
which one and how it starts; the current one is marked. A click, or arrow keys
then Enter, jumps to it through upstream's own "back to the question" jump, so
rows the virtualized transcript or the render window has not mounted are
reached too. Ticks are spaced by order, not by height, and when they would be
closer than 6 px only a sample is drawn; the pointer still picks the nearest
message. A history loaded only in part shows a button that loads the rest
(not during a reply). The rail follows sends, session switches and reloads,
steps around the workspace panel's edge handle, is thinner below 900 px and
hidden at 640 px and below.

**Long transcripts.** With 40 messages or more, those far off screen are skipped
by the browser's layout and paint (`content-visibility`), each at the height it was
measured at, so nothing moves; near the view they are ordinary rows again. On 1000
messages a redraw takes about a third of the time. A message whose content arrives after the
redraw, such as a diagram, keeps its height meanwhile, so a reader of old messages
is not pushed away. Desktop only: touch browsers keep upstream's rules.

All are new files; the overlay adds a stylesheet and a script tag, and stops
the build if any upstream name the script relies on has moved.

## What it does not cover

- `package.json` dev tooling (ESLint) — never shipped.
- Libraries a bundle embeds, other than Mermaid's tree (rebuilt and audited
  package by package): KaTeX, PDF.js, Prism, xterm, js-yaml and
  streaming-markdown ship as upstream publishes them.
- Network features a user has to invoke (OAuth sign-in, cloud TTS and
  transcription, the extension gallery, hosted model providers) remain. Offline
  they fail and do nothing else.

## Releasing

Run the **release** workflow with the upstream tag and version, e.g.
`exp-v0.52.416` / `0.52.416`. With `publish` off it builds and verifies only.

**Versions** keep upstream's, so each release names what it was built from
(`overlay/release_version.py` holds a release to this):

| Version | Built from |
|---|---|
| `X.Y.Z` | upstream `vX.Y.Z` or `exp-vX.Y.Z`, with the overlay as it was |
| `X.Y.Z.N` (N from 1) | the same upstream release, with horo's Nth overlay revision (a feature or fix of ours) |
| either, plus `.postN` | the same code, rebuilt with raised dependencies |

pip orders them `0.52.544 < 0.52.544.post1 < 0.52.544.1 < 0.52.544.2 < 0.52.545`.
A new upstream release starts again at `X.Y.Z`, carrying every overlay change.

One-time setup (repository settings and PyPI):

1. Set `horo` as the default branch.
2. Create environments `testpypi` and `pypi`; give `pypi` a required reviewer.
3. Add a Sonatype Guide personal access token as the `SONATYPE_GUIDE_TOKEN` secret.
4. On PyPI and TestPyPI, add a pending Trusted Publisher: project
   `horo-next-webui`, owner `iscodesnippet2`, repository `horo-next-webui`,
   workflow `release.yml`, environment `pypi` / `testpypi` respectively.

## Running locally

```bash
git clone --depth 1 --branch exp-v0.52.416 https://github.com/nesquena/hermes-webui.git upstream
python overlay/horo_overlay.py upstream 0.52.416
python overlay/security_bump.py upstream --notes release-notes.md
HORO_NPM="npx -y npm@11.21.0" python overlay/vendor_assets.py upstream --notes release-notes.md
python overlay/source_dist.py prepare upstream 0.52.416 exp-v0.52.416
(cd upstream && uv build --out-dir ../dist)
python overlay/source_dist.py verify dist/horo_next_webui-0.52.416.tar.gz dist/horo_next_webui-0.52.416-py3-none-any.whl 0.52.416
python overlay/verify_wheel.py dist/horo_next_webui-0.52.416-py3-none-any.whl 3.12 0.52.416
python -m unittest discover -s overlay/tests -p 'test_*.py'
```

Requires `packaging`, `uv`, and Node 22 with npm. Without the Sonatype token,
`overlay/tests/sonatype_replay.py` serves Sonatype's known answers (point
`SONATYPE_GUIDE_URL` at it) so versions match CI; it proves the pipeline, not
the data. To change the Mermaid build, edit `overlay/mermaid/package.json` and
regenerate the lock with `npm install --package-lock-only --ignore-scripts
--before=<14 days ago>`.
