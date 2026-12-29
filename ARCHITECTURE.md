# ARCHITECTURE.md — how blender-mcp is built

Status: proposed structure to confirm during M1; update this file in the same
change as any structural edit.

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

## Repository layout (suggested, to confirm)

```
pyproject.toml, manifest.json, server.py   # package, MCPB bundle, entry shim
src/blender_mcp/
  cli.py, config.py, server.py, http.py
  bridge.py, backends.py, processes.py
  install.py, doctor.py
  addon/blender_mcp_bridge/__init__.py, core.py, headless_main.py
tests/unit/, tests/integration/
scripts/checkpoint.py, build-dist.sh
docs/TOOLS.md, docs/DEVELOPMENT.md
.github/ISSUE_TEMPLATE/, workflows/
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
- Live add-on: `register()` starts the server and registers a persistent timer;
  `unregister()` stops both and removes `live.json`. File-open RPC is handled
  carefully because Blender clears timers on file load; verify and re-arm with a
  persistent `load_post` handler if needed, otherwise refuse live file switching
  with a clear message and document the limitation.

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

## Open decisions

| ID | Decision | Default |
|---|---|---|
| D1 | Live `file.open` after `wm.open_mainfile`. | Preferred: persistent `load_post` handler re-arms the timer; fallback: refuse live switching with instructions, headless still switches. Verify in M3. |
| D2 | Export operator keyword arguments in Blender 5.3. | Inspect `bpy.ops.wm.*_export.get_rna_type()` at M3 and pass only supported keywords. |
| D3 | Render engine names in headless mode. | Accept `BLENDER_EEVEE`, `CYCLES`, `BLENDER_WORKBENCH`; integration tests use the fastest engine that renders reliably under Flatpak. |
| D4 | Add-on packaging: legacy `scripts/addons` package vs extension. | Legacy user add-on package for v0.1; verified by headless enable test. |
