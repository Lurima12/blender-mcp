# Developer guide

This file holds architecture, testing, packaging, and remote-access details that
are intentionally kept out of the end-user README. Requirements live in
[`INTERFACE.md`](../INTERFACE.md), limits in [`CRITERIA.md`](../CRITERIA.md), and
the current state in [`PROGRESS.md`](../PROGRESS.md).

## Live-first design

Although every tool defaults to `backend="auto"`, the product priority is
**live Blender first**:

1. `auto` probes the live add-on bridge first; when it answers, every tool uses
   the Blender window that is already open (scene/object/material edits, render,
   export, save, open file).
2. The installer's default path installs the add-on **and enables it in user
   preferences** when Blender is closed, so starting Blender is enough to go live.
3. Headless is the fallback for automation, CI-like use, or when no live bridge
   answers. `auto` only starts the headless process after the live probe fails.

Live behavior is covered by the integration test suite (live GUI edits, live
render/export, live file switching, then explicit-live failure and automatic
headless fallback).

## Repository layout

```
src/blender_mcp/
  cli.py            blender-mcp entry point (serve, install-bridge, doctor)
  config.py         environment variables, paths, Flatpak command builder
  server.py         MCPServer + 17 typed blender_* tools
  http.py           Streamable HTTP, bearer middleware, Host/Origin checks
  bridge.py         loopback JSON-line client, live discovery/probe
  backends.py       auto/live/headless resolution, managed headless session, runtime staging
  operations.py     typed operations, PNG/output verification, subprocess helper, live background worker
  paths.py          home/Flatpak visibility and render/export/save path rules
  blender_paths.py  asks the selected Blender for its user scripts/add-ons directory (cached)
  install.py        add-on installer + preference enable
  doctor.py         diagnostics
  files.py          atomic writes, 0600 token files
  addon/blender_mcp_bridge/{__init__.py, server.py, actions.py}
  addon/headless_main.py, addon/worker_main.py
tests/unit/         fast tests with fake TCP/HTTP servers; no Flatpak needed
tests/integration/  real Flatpak Blender tests (headless + live GUI)
scripts/            checkpoint.py, build-dist.sh, clean-install-check.sh
docs/               TOOLS.md, DEVELOPMENT.md
```

## Running from source

```bash
uv venv
uv pip install -e . pytest ruff
.venv/bin/blender-mcp --version
.venv/bin/python -m pytest tests/unit -q
.venv/bin/python -m pytest tests/integration -q   # needs Flatpak Blender + display for live test
.venv/bin/ruff check src tests scripts
```

Integration tests create throwaway files and config dirs under
`~/.cache/blender-mcp-tests/` (not `/tmp`: Flatpak Blender cannot see host
`/tmp`) and remove them afterwards. The live test isolates Blender's user
config/scripts with `BLENDER_USER_CONFIG`, `BLENDER_USER_SCRIPTS`, and
`BLENDER_MCP_ADDONS_DIR`, so it does not touch your real Blender preferences or
add-ons. It opens a Blender GUI window for that throwaway profile and closes it
afterwards.

## Runtime selection (Flatpak or native)

`BLENDER_MCP_RUNTIME` (`--runtime` on `serve`, `doctor`, `install-bridge`) selects how
Blender is launched:

| Setting | Behaviour |
|---|---|
| `auto` (default) | Use Flatpak `org.blender.Blender` (`flatpak info` must succeed); otherwise search `PATH` for `blender`. |
| `flatpak` | Force `flatpak run --command=blender <app>`; fails with `app_not_found` if missing. |
| `native` | Force native `blender` on `PATH`; fails with `app_not_found` if missing. |
| `BLENDER_MCP_BLENDER_CMD` set | Highest priority: its words become the command prefix; `uses_flatpak()` is false. |

Flatpak-only rules (`--env=` flags, `path_not_visible_to_flatpak`, `flatpak ps`
detection) apply only when `uses_flatpak()` is true. The live add-on works the
same in both runtimes; its installation location is discovered dynamically (below).

## Add-on path detection

`addons_dir` is no longer hardcoded to Blender 5.3. When `BLENDER_MCP_ADDONS_DIR`
is not set, `blender_paths.py` starts the selected Blender with
`-b --python-exit-code 1 --python-expr ...` and prints a JSON marker containing
`bpy.utils.user_resource('SCRIPTS')` and `bpy.app.version_string`. The add-ons
directory is `<scripts>/addons`; this works for Flatpak
(`~/.var/app/org.blender.Blender/config/blender/5.3/scripts/addons`), native
(`~/.config/blender/5.3/scripts/addons`), and other versions. The result is
cached in `~/.config/blender-mcp/blender_paths.json` and used as a fallback if
Blender cannot start. `install-bridge` and `doctor` both use this resolver;
`BLENDER_MCP_ADDONS_DIR` remains an explicit escape hatch. The Flatpak and
native GUI share the same bridge files and token; the installer passes
`BLENDER_USER_SCRIPTS=<scripts>` to the selected Blender for the enable step.

## Background worker for live render/export

Live renders/exports must not block Blender's main thread, but `bpy` work cannot
be moved to a Python thread. Approach:

1. The main-thread bridge action `file.snapshot` validates/applies any render
   settings (marking the live scene dirty), then writes a temporary copy with
   `bpy.ops.wm.save_as_mainfile(copy=True)` (does not change the open file) and
   returns the selected object names. The snapshot co-locates with the saved
   `.blend` when its directory is writable so relative asset paths keep working;
   otherwise it goes to `<config>/worker/`.
2. The MCP host writes a job JSON and runs a separate
   `blender -b --factory-startup <snapshot.blend> --python worker_main.py -- <job>`
   process. `--factory-startup` is essential: without it the worker would load
   the bridge add-on from preferences, register a second bridge, overwrite
   `live.json`, and delete it on exit.
3. The worker reuses `BlenderActions` (mode `worker`) for `render.image` /
   `export.scene`, re-selects the live selection for `selected_only=true`, and
   writes a result JSON. The host waits with the tool timeout, verifies the
   PNG/file, and cleans up snapshot/job/result files in a `finally` block.
4. The live result carries `background_worker: true`, `execution:
   "background_worker"`, and `snapshot_used: true`. The integration test starts
   a live render in a thread and calls `blender_get_state` repeatedly while it
   runs; every call must answer in under 1 second on the live backend.

Headless mode still renders/exports synchronously inside the managed process.

## How the bridge works

- The MCP server and Blender exchange one JSON line per TCP connection:
  `{"id", "token", "action", "params"}` → `{"id", "ok", "result" | "error"}`.
  Listeners bind `127.0.0.1` on an OS-assigned port; the port goes into
  `live.json` (or `headless.ready`), never the token.
- **Threading rule:** `bpy` is not thread-safe. Socket threads only parse JSON,
  verify the token with `hmac.compare_digest`, enqueue a `PendingRequest`, and
  wait on an `Event`. All `bpy` access happens on the main thread: in the live
  add-on inside a timer callback registered with
  `bpy.app.timers.register(_poll, ..., persistent=True)`, and in headless mode
  inside the `while` loop of `headless_main.py`.
- `persistent=True` is what lets `blender_open_file` call `wm.open_mainfile` in
  the live GUI and keep the bridge polling afterwards. This is covered by the
  live integration test (save copy → reopen original → read objects/materials).
- Actions live in `actions.py` (one method per RPC action). File-save, object,
  material, render, and Python edits mark the bridge dirty; `bpy.data.is_dirty`
  is also consulted, because Python data-API edits and background mode do not
  reliably set Blender's own flag. `file.open` and the host's headless restart
  both refuse to discard unsaved changes unless `discard_unsaved=true`.
- Render/export verify real output on the host: stale files are removed first,
  then the PNG signature/IHDR dimensions or export file size are checked.
- Live/headless discovery: plugin writes `live-<pid>.json` plus legacy `live.json`;
  the host reads per-pid files first (ignoring legacy while present) and shares
  `live.token`. If several editors answer, `BLENDER_MCP_LIVE_FILE` selects one;
  otherwise `multiple_live_sessions` lists the candidates. Stale discovery fails
  a 0.5 s ping and `auto` falls back to headless; explicit live returns
  `live_bridge_unavailable` with setup instructions.

## Undo, backups, and headless session isolation

- **Undo (live only):** `BlenderActions._push_undo(label)` calls
  `bpy.ops.ed.undo_push(message="MCP: ...")` after scene create, object add/update/delete,
  material create/assign, render settings, and non-empty Python execution. Each call
  is one undo step. Headless and worker modes skip it. The live integration test adds
  `UndoTemp`, calls `bpy.ops.ed.undo()` from `blender_execute_python`, and confirms the
  object is gone; the bridge remains alive afterwards. Note: `bpy.data.is_dirty`
  can lag one tick after `save_as_mainfile` in a timer callback, so `file.save`
  explicitly reports `dirty: false`.
- **Backups:** `blender_backup_file(label?)` resolves the active backend and sends
  `file.snapshot` with a destination under `<config>/backups/files/`. `file.snapshot`
  uses `save_as_mainfile(copy=True)` so the current session (even unsaved) is captured
  without changing the open file or clearing the dirty flag. Files are mode `0600`
  and use a UTC timestamp plus sanitized label; collisions get a numeric suffix.
- **Headless session isolation:** each `HeadlessSession` gets a random id and uses
  `headless-<id>.token` (0600), `headless-<id>.port`, and `headless-<id>.ready`; the
  id is passed to Blender as `BLENDER_MCP_HEADLESS_ID` (via `flatpak run --env=` in
  Flatpak mode). `headless_main.py` uses those names (legacy fixed names supported
  when no id is set). Two MCP servers can share one config dir; closing one session
  removes only its files. The live add-on writes `live-<pid>.json` per window
  plus a legacy `live.json`; with several windows, select one via
  `BLENDER_MCP_LIVE_FILE`/`--live-file` or get `multiple_live_sessions`.

## Files and environment

| Path | Purpose | Mode |
|---|---|---|
| `~/.config/blender-mcp/live.token` | Shared live bridge token. | `0600` |
| `~/.config/blender-mcp/live-<pid>.json` | Per-window live discovery (port, pid, filepath, version). | `0644` |
| `~/.config/blender-mcp/live.json` | Legacy live discovery copy for older servers; ignored by the host when per-pid files exist. | `0644` |
| `~/.config/blender-mcp/headless.token` / `.port` | Per-session headless credentials/port. | `0600` / `0644` |
| `~/.config/blender-mcp/headless.ready` | Written by the headless bridge after listening. | `0644` |
| `~/.config/blender-mcp/runtime/` | Copy of `headless_main.py` + `blender_mcp_bridge/*.py` readable inside Flatpak. | dir `0700` |
| `~/.config/blender-mcp/http.token` | Auto-generated HTTP bearer token. | `0600` |
| `~/.var/app/org.blender.Blender/config/blender/5.3/scripts/addons/blender_mcp_bridge/` | Installed user add-on (legacy package). | default |
| `~/.config/blender-mcp/backups/` | Backups when the installer replaces a differing add-on. | dir `0700` |

| Variable | Default | Purpose |
|---|---|---|
| `BLENDER_MCP_BACKEND` | `auto` | `auto`, `live`, or `headless`; when set to live/headless, `"auto"` follows it. |
| `BLENDER_MCP_RUNTIME` | `auto` | `auto`, `flatpak`, or `native`. |
| `BLENDER_MCP_FILE` | unset | `.blend` file opened when the headless session starts lazily. |
| `BLENDER_MCP_LIVE_FILE` | unset | Select the live Blender window whose open file matches this path when several answer. |
| `BLENDER_MCP_FLATPAK_APP` | `org.blender.Blender` | Flatpak app id. |
| `BLENDER_MCP_BLENDER_CMD` | unset | Highest-priority command prefix replacing both Flatpak and native discovery (e.g. `/opt/blender`). |
| `BLENDER_MCP_TIMEOUT` | `30` | Bridge request timeout in seconds. |
| `BLENDER_MCP_HTTP_TOKEN` | unset | HTTP bearer token (≥16 chars); overrides the generated token file. |
| `BLENDER_MCP_CONFIG_DIR` | `~/.config/blender-mcp` | Config/token/runtime dir; must be under `$HOME` for Flatpak. |
| `BLENDER_MCP_ADDONS_DIR` | detected from Blender | Override where `install-bridge` copies the add-on and `doctor` looks for it. |
| `BLENDER_USER_CONFIG`, `BLENDER_USER_SCRIPTS`, `BLENDER_USER_EXTENSIONS` | unset | If set in the host environment, passed through to Flatpak Blender; used for isolated test profiles. |

## Installer details

`install-bridge` copies `blender_mcp_bridge/` (`__init__.py`, `server.py`,
`actions.py`) into the add-ons directory (backing up any differing copy under
`~/.config/blender-mcp/backups/`), stages runtime scripts, and ensures
`live.token` exists with mode `0600`. If no Blender is running (checked with
`flatpak ps --columns=application`, or `pgrep -x blender` for custom commands)
and `--no-enable` was not passed, it launches Flatpak Blender in background mode
with `bpy.ops.preferences.addon_enable(module="blender_mcp_bridge")` followed by
`bpy.ops.wm.save_userpref()`, and checks for the
`BLENDER_MCP_ADDON_ENABLED=True` marker. If Blender is running, preferences are
not touched; the command prints the manual enable/restart step. The add-on
registration avoids touching `bpy.data` because Blender exposes `_RestrictData`
while add-ons register at startup.

## Remote HTTP setup

The default `127.0.0.1` bind plus an SSH tunnel covers a client on another
computer that can run SSH. For cloud clients that need a public HTTPS URL, put
a TLS reverse proxy on the same machine and keep the MCP server on loopback.
Example (Caddy; adapt for nginx or another TLS proxy):

```caddyfile
mcp.example.com {
    reverse_proxy 127.0.0.1:8766
}
```

```bash
TOKEN=$(cat ~/.config/blender-mcp/http.token)
blender-mcp serve --transport http --host 127.0.0.1 --port 8766
# In the client: URL https://mcp.example.com/mcp
# Header: Authorization: Bearer $TOKEN
```

Direct non-loopback binds are refused unless you pass both `--allow-remote` and
at least one `--allowed-host`; for browser-based clients also pass
`--allowed-origin` for each allowed origin. Those flags only relax the bind and
Host/Origin checks — they do **not** add TLS. Anyone who obtains the token can
run arbitrary Python and edit or save files on your machine. Use a long random
token, rotate it by deleting/regenerating `http.token` or changing
`BLENDER_MCP_HTTP_TOKEN`, restrict access at the proxy (IP allowlist, SSO), and
never port-forward plain HTTP. The server validates `Host`/`Origin` headers via
the MCP SDK's DNS-rebinding protection and rejects every unauthenticated HTTP
request with 401 before it reaches MCP.

## Packaging

- `scripts/build-dist.sh` builds wheel/sdist and runs `npx @anthropic-ai/mcpb
  validate manifest.json` + `npx @anthropic-ai/mcpb pack . dist/blender-mcp.mcpb`.
  The bundle uses the MCPB `uv` runtime (`manifest_version 0.4`,
  `server.type = "uv"`), so it needs no bundled virtualenv.
- `manifest.json` points at `server.py`, which adds `src/` to `sys.path` and
  calls `blender_mcp.cli.main`. `.mcpbignore` keeps tests, docs, caches, and
  local artifacts out of the archive.
- Clean install is verified through `uvx` and `pipx` from the GitHub repository,
  not only from a local checkout.

## Checkpoint rule

`python scripts/checkpoint.py --check-only` validates required docs, the
`PROGRESS.md` STATE block, the `CHANGELOG.md` Unreleased section, secret/token
patterns, absolute owner home paths, and the full git history. To checkpoint:

```bash
python scripts/checkpoint.py --message "feat(scope): ..." --tag checkpoint-vX.Y.Z
```

The script updates the `updated:` date in the STATE block, stages everything,
commits, and creates the annotated tag. `.github/workflows/ci.yml` runs unit
tests, ruff, and the check-only gate on pushes and pull requests.

## Known limitations

- Tested with Blender 5.3.0 Flatpak and native Linux build. Add-on paths are
  detected at runtime, so other Blender versions/install layouts should work as
  long as Blender can start and report `bpy.utils.user_resource('SCRIPTS')`.
- Live render/export workers use a second Blender process, so memory/GPU usage is
  higher while a job runs. A read-only source folder forces the snapshot into
  the server config directory, where relative asset paths may resolve
  differently. If a worker times out it is terminated and the snapshot/job
  files are removed.
- `blender_execute_python` marks the file dirty conservatively even if the code
  only read data, so opening another file afterwards needs a save or
  `discard_unsaved=true`. It also pushes one undo step in live mode.
- Headless sessions are isolated per server process via session ids, and live
  windows use `live-<pid>.json` + `BLENDER_MCP_LIVE_FILE` selection. Live
  multi-window selection is unit-tested; a two-window live GUI integration test
  was not run.
- Undo steps are per bridge call; arbitrary Python can still leave Blender's
  undo stack in a state that doesn't fully match external side effects (files
  written, exports, etc.). Use `blender_backup_file` or git for critical work.
- Blender 4.x is not verified; only 5.3.0 Flatpak/native are tested.
- Background render/export still spawns a second Blender process (extra
  RAM/GPU); `execution="main_thread"` is available as a blocking fallback.

## Backlog completed on 2026-12-30 (v0.4.0)

The 2026-12-30 backlog (CR-3) is complete except B-5, which the owner deferred
on 2026-12-30 (K8) and is not active work. Tasks are kept as design notes;
current shipped behavior is v0.4.0. Task IDs match `PROGRESS.md`.

### B-1 — Worker snapshots, read-only folders, resource cost (done)

- `file.snapshot` now calls `save_as_mainfile(filepath=path, copy=True, relative_remap=True)`.
  A manual Blender probe with a relative image (`//tex.png`) saved to a
  read-only project folder and a snapshot in another directory produced
  `//../proj/tex.png` resolving to the original file in the snapshot.
- `blender_render_image` / `blender_export_scene` accept
  `execution="worker"` (default, background snapshot worker) or
  `execution="main_thread"` (synchronous live GUI RPC, blocks UI, no snapshot,
  result reports `execution: "main_thread"`). Both paths are exercised in the
  live integration test. Worker snapshot cost remains: a second Blender process
  uses extra RAM/GPU while running; there is no automated read-only textured
  live-worker integration test (manual probe + sync fallback + timeout test).

### B-2 — Undo/redo coverage beyond object add (done)

- Live test helper runs undo/redo via `blender_execute_python(read_only=True)`
  so the helper itself does not push an undo step and clear redo. Verified:
  add object → undo/redo; delete object → undo/redo; object update → undo/redo
  (location restored/reapplied); material create → undo removes/redo restores;
  material assign → undo clears slot/redo restores; bridge stays live after each.
- Each tool call remains one undo step; no multi-step grouping. External side
  effects and background worker output files are outside Blender's undo stack.

### B-3 — Multiple live Blender instances per config directory (done)

- Add-on writes `live-<pid>.json` and legacy `live.json`; `read_live_infos()`
  prefers per-pid files. `probe_live_instances()` pings each; `select_live()`
  uses `BLENDER_MCP_LIVE_FILE` (`--live-file`) to match the resolved filepath,
  returns None when nothing/selector doesn't match, or raises
  `multiple_live_sessions` with `details.files/ports` when ambiguous.
  `doctor` lists all instances. Unit test covers two fake live servers,
  ambiguity, selection, stale files, legacy suppression; existing single live
  integration test still passes. A two-window live GUI test was not run.

### B-4 — `blender_execute_python` read-only flag (done)

- New `read_only: bool = false` parameter; result includes `read_only`.
  `read_only=true` skips `_mark_dirty()` and `_push_undo`; default remains
  conservative. Unit/headless integration test asserts a clean saved session
  stays clean after `read_only=true` and becomes dirty with default code; live
  test asserts the same in live mode. Schema/README/TOOLS updated.

### B-5 — Blender 4.x compatibility (deferred 2026-12-30)

- **Status:** postponed by the owner on 2026-12-30 (PROGRESS K8). Not active
  work; reopen only when the owner asks.
- Still unverified: no Blender 4.x build was tested. Dynamic add-on path
  detection and runtime selection are version-agnostic, but action APIs
  (`undo_push`, exporter keywords, render properties) are only tested on 5.3.0.
  If reopened: run the suites with isolated profiles on a 4.2 LTS/4.5 build and
  add shims or keep the 5.3 requirement. Long-term option: package as a Blender
  extension instead of legacy `scripts/addons`.

### B-6 — Worker timeout/crash cleanup tests (done)

- Live integration test invokes `blender_render_image(..., timeout_seconds=1)`
  in worker mode, expects `render_timed_out`, verifies the live bridge still
  answers `state`, no `.*.mcp-snapshot-*.blend` remains in the project dir, and
  the config `worker/` dir has no leftover job/result/snapshot files. Worker
  non-zero exits without a result are handled by the same `finally` cleanup and
  error path in `_run_live_worker`.

## Remaining limitations after v0.4.0

- Blender 4.x compatibility (B-5) is deferred by the owner (2026-12-30). Only
  Blender 5.3.0 Flatpak/native are tested and supported for now.
- Two-window live Blender selection is unit-tested, not live-GUI-tested with
  two windows. Workers use a second process (RAM/GPU); read-only relative asset
  remap was verified manually, not in an automated textured live render test.
- Undo is per bridge call; arbitrary Python/external side effects are not fully
  represented.
