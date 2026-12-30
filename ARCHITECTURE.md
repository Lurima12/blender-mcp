# ARCHITECTURE.md — how blender-mcp is built

Status: implemented through M2 (2026-12-29); update this file in the same change
as any structural edit. **Live-first:** `auto` probes and prefers the live
add-on bridge; headless is the fallback and the installer auto-enables the
add-on when Blender is closed.

## Components

```
MCP client ──stdio──┐
MCP client ──HTTP───┤ (bearer auth, optional remote via reverse proxy)
                    ▼
            blender-mcp (Python, MCPServer)
              ├─ BackendManager: auto → live ping → headless fallback
              ├─ BridgeClient: line-delimited JSON over 127.0.0.1 TCP
              ├─ ProcessRunner: open/save/switch for managed headless process
              └─ Installer: add-on copy, enable via Blender, tokens
                    │
        ┌───────────┴────────────┐
        ▼                        ▼
 live GUI add-on           managed headless Blender
 (bpy.app.timers polls     (blender -b --python,
  queue on main thread;     main-thread queue loop;
  socket thread enqueues)   socket thread enqueues)
        │                        │
        └──── same handler functions in addon/bridge core ────┘
```

## Threading rule (critical)

`bpy` is not thread-safe. Socket accept/read threads only parse JSON, check the
token, enqueue a request, and wait on an `Event`. All `bpy` access happens on
the main thread: in live mode inside a persistent `bpy.app.timers` callback; in
headless mode inside the `while` loop of the `-b --python` script. One request
is executed at a time.

## Repository layout (implemented)

```
pyproject.toml, manifest.json, server.py, .mcpbignore   # package, MCPB bundle, shim
src/blender_mcp/
  cli.py, config.py, server.py, http.py, errors.py
  bridge.py, backends.py, operations.py, paths.py, files.py
  blender_paths.py, install.py, doctor.py
  addon/headless_main.py, addon/worker_main.py
  addon/blender_mcp_bridge/__init__.py, server.py, actions.py
tests/unit/, tests/integration/
scripts/checkpoint.py, build-dist.sh, clean-install-check.sh
docs/TOOLS.md, docs/DEVELOPMENT.md
.github/ISSUE_TEMPLATE/, workflows/ci.yml
```

## Files and paths

| Path | Purpose | Mode |
|---|---|---|
| `~/.config/blender-mcp/live.token` | Token shared by installer, add-on, and server. | `0600` |
| `~/.config/blender-mcp/live.json` | Non-secret discovery: port, pid, file, version. | `0644` |
| `~/.config/blender-mcp/headless.token` | Per-session token written by the server. | `0600` |
| `~/.config/blender-mcp/headless.port` | Explicit port chosen by the server. | `0644` |
| `~/.config/blender-mcp/headless.ready` | Written by bridge after listening + auth ready. | `0644` |
| `~/.config/blender-mcp/runtime/` | Copy of headless bridge scripts readable inside Flatpak. | dir `0700` |
| `~/.config/blender-mcp/http.token` | Auto-generated HTTP bearer token. | `0600` |
| `~/.var/app/org.blender.Blender/config/blender/5.3/scripts/addons/blender_mcp_bridge/` | Installed add-on (legacy user add-on package). | default |

Secrets never go into `live.json` or ready/port files. The add-on reads the
live token from the `0600` file, so manual installation still needs
`blender-mcp install-bridge` once to create it.

## Bridge protocol

One request per TCP connection, one JSON line each way, UTF-8:

```
→ {"id":"1","token":"<hex>","action":"object.add","params":{...}}
← {"id":"1","ok":true,"result":{...}}
← {"id":"1","ok":false,"error":{"code":"object_not_found","message":"..."}}
```

- Listener binds `127.0.0.1` on an OS-assigned port; port, pid, file, version go
  into `live.json` (or the headless ready file). Tokens compare in constant time.
- Max request line 8 MiB; malformed JSON or a bad token closes with an error.
- Headless script: reads token + port files, starts the socket thread, writes
  the ready file, then loops processing queued requests. `shutdown` stops the
  loop, joins the socket thread, removes ready/discovery files, closes Blender.
- Live add-on: `register()` starts the server and registers a timer with
  `persistent=True`; `unregister()` stops both and removes `live.json`. Blender
  keeps persistent timers across `wm.open_mainfile`, so the live bridge stays
  alive after `file.open` (verified by the live integration test). During
  startup registration `bpy.data` may be `_RestrictData`, so `register()` avoids
  touching data and records the filepath through a guarded helper.
- Dirty tracking: actions mark an internal flag for data-API edits (scene,
  object, material, render, Python); `bpy.data.is_dirty` is OR-ed in for user
  edits. `file.save` and `file.open` reset the flag.

## Actions (RPC surface)

`ping`, `state`, `file.open`, `file.save`, `scene.list`, `scene.create`,
`scene.set`, `object.list`, `object.get`, `object.add`, `object.update`,
`object.delete`, `material.list`, `material.create`, `material.assign`,
`render.image`, `export.scene`, `python.execute`, `shutdown`.

`state` includes `dirty` (`bpy.data.is_dirty`) and `filepath`; host-level tools
use it to guard unsaved data before opening another file or restarting the
headless process.

## Backend lifecycle

- Live probe: read `live.json`, require live token, TCP ping with short timeout
  (0.5 s). A stale file falls back to headless under `auto`.
- Headless session: one managed `blender -b --factory-startup --python
  <runtime>/headless_main.py` process per server instance. `blender_open_file`
  stops the old process (after dirty check) and starts a new one with the file
  argument. New sessions start from Blender's factory startup scene.
- Shutdown: RPC `shutdown`, then terminate/kill the child; stale files removed.
- Locking: one re-entrant lock in `BackendManager` serializes switches and
  requests. HTTP sessions share that manager.

## Installer

`install-bridge` copies the add-on package into the verified user scripts path,
backing up any differing existing copy under `~/.config/blender-mcp/backups/`,
creates/reuses `live.token` at `0600`, and—if no Blender GUI process is running
and `--no-enable` was not passed—runs Flatpak Blender headless to call
`bpy.ops.preferences.addon_enable(module="blender_mcp_bridge")` and
`bpy.ops.wm.save_userpref()`. If Blender is running, it skips enabling and
prints the manual Preferences step plus restart.

## Security boundaries

- MCP stdio inherits the launcher's user; no network listener.
- MCP HTTP always requires `Authorization: Bearer <token>`. Requests carry
  Host/Origin checks (MCP SDK DNS-rebinding protection). Remote binds are opt-in
  (`--allow-remote --allowed-host`), plain HTTP is documented as loopback-only,
  and remote deployments must terminate TLS in a reverse proxy.
- Python execution is intentionally unrestricted inside Blender's user context.
  README safety notes say so plainly; backups are the user's protection.
- Logs go to stderr and never print tokens or full request auth headers.
- The add-on registers no automatic file-write handlers; it only acts on
  explicit bridge requests.

## Resolved decisions

| ID | Decision | Outcome |
|---|---|---|
| D1 | Live `file.open` after `wm.open_mainfile`. | A `persistent=True` timer keeps polling across file loads; live open works and is covered by the GUI integration test (save copy, reopen original, read objects/materials). |
| D2 | Export operator keyword arguments in Blender 5.3. | Verified exact keywords: glTF (`export_format`/`use_selection`/`export_apply`), FBX (`use_selection`/`use_mesh_modifiers`), OBJ/STL (`export_selected_objects`/`apply_modifiers`). All five formats tested. |
| D3 | Render engine names in headless mode. | `BLENDER_EEVEE`, `CYCLES`, `BLENDER_WORKBENCH` all render under Flatpak in background mode. Cycles (4 samples) and Workbench are fast; first EEVEE render compiles shaders (~19 s on the test machine). |
| D4 | Add-on packaging: legacy `scripts/addons` package vs extension. | Legacy user add-on package installed under `config/blender/5.3/scripts/addons`; auto-enable via `bpy.ops.preferences.addon_enable` verified in an isolated profile. |
| D5 | Reliable unsaved-change detection. | Bridge tracks its own dirty flag plus `bpy.data.is_dirty`; `file.open` and headless restarts refuse dirty state unless `discard_unsaved=true`. |
| D6 | Flatpak and native runtimes (CR-1). | RuntimeChoice resolves custom command > Flatpak (auto) > native `blender` on PATH. `uses_flatpak()` gates Flatpak `--env` flags and path restrictions. Add-ons directory is discovered by asking the selected Blender (`blender_paths.py`), cached in `blender_paths.json`; `BLENDER_MCP_ADDONS_DIR` overrides. Native Blender 5.3 live + headless verified. |
| D9 | Backlog fixes (CR-3). | `file.snapshot` uses `save_as_mainfile(..., copy=True, relative_remap=True)` so relative assets keep resolving when a read-only folder moves the snapshot to config storage; render/export accept `execution="worker"|"main_thread"` for a blocking fallback; `blender_execute_python(read_only=true)` skips dirty/undo; plugin writes `live-<pid>.json` + legacy `live.json`, host prefers per-pid files and selects via `BLENDER_MCP_LIVE_FILE` or raises `multiple_live_sessions`; live test covers undo/redo for add/delete/update/material and worker timeout cleanup (kill + unlink). B-5 (Blender 4.x) is deferred by the owner (2026-12-30). |
| D8 | Undo, backups, and headless isolation (CR-2). | `_push_undo(label)` calls `bpy.ops.ed.undo_push("MCP: ...")` after each live typed mutation and non-empty Python execution; `blender_backup_file` snapshots via `file.snapshot` into `backups/files/` with mode 0600; each headless session uses a random id (`headless-<id>.{token,port,ready}` via `BLENDER_MCP_HEADLESS_ID`, legacy names supported), so concurrent servers sharing a config dir do not clobber each other. `file.save` reports `dirty: false` explicitly because `bpy.data.is_dirty` may lag a tick after saving in a timer callback. |
| D7 | Non-blocking live render/export (CR-1). | Main-thread `file.snapshot` applies render settings and writes a temporary copy (`save_as_mainfile(copy=True)`), preserving dirty state and selection names. Host runs a separate `blender -b --factory-startup snapshot.blend --python worker_main.py` job, waits with timeout, verifies output, and cleans up. `--factory-startup` prevents the worker from loading the bridge add-on (which would overwrite/delete `live.json`). Integration test proves bridge calls stay <1 s while a live render runs. |
