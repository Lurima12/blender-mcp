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
  operations.py     typed operations, PNG/output verification, subprocess helper
  paths.py          home/Flatpak visibility and render/export/save path rules
  install.py        add-on installer + headless preference enable
  doctor.py         diagnostics
  files.py          atomic writes, 0600 token files
  addon/blender_mcp_bridge/{__init__.py, server.py, actions.py}
  addon/headless_main.py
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
- Live/headless discovery: `live.json` + `live.token`; a stale `live.json` fails
  a 0.5 s ping and `auto` falls back to headless. Explicit live returns
  `live_bridge_unavailable` with setup instructions.

## Files and environment

| Path | Purpose | Mode |
|---|---|---|
| `~/.config/blender-mcp/live.token` | Shared live bridge token. | `0600` |
| `~/.config/blender-mcp/live.json` | Live discovery (port, pid, filepath, version). | `0644` |
| `~/.config/blender-mcp/headless.token` / `.port` | Per-session headless credentials/port. | `0600` / `0644` |
| `~/.config/blender-mcp/headless.ready` | Written by the headless bridge after listening. | `0644` |
| `~/.config/blender-mcp/runtime/` | Copy of `headless_main.py` + `blender_mcp_bridge/*.py` readable inside Flatpak. | dir `0700` |
| `~/.config/blender-mcp/http.token` | Auto-generated HTTP bearer token. | `0600` |
| `~/.var/app/org.blender.Blender/config/blender/5.3/scripts/addons/blender_mcp_bridge/` | Installed user add-on (legacy package). | default |
| `~/.config/blender-mcp/backups/` | Backups when the installer replaces a differing add-on. | dir `0700` |

| Variable | Default | Purpose |
|---|---|---|
| `BLENDER_MCP_BACKEND` | `auto` | `auto`, `live`, or `headless`; when set to live/headless, `"auto"` follows it. |
| `BLENDER_MCP_FILE` | unset | `.blend` file opened when the headless session starts lazily. |
| `BLENDER_MCP_FLATPAK_APP` | `org.blender.Blender` | Flatpak app id. |
| `BLENDER_MCP_BLENDER_CMD` | unset | Command prefix replacing `flatpak run --command=blender <app>` (e.g. a custom Blender binary). |
| `BLENDER_MCP_TIMEOUT` | `30` | Bridge request timeout in seconds. |
| `BLENDER_MCP_HTTP_TOKEN` | unset | HTTP bearer token (≥16 chars); overrides the generated token file. |
| `BLENDER_MCP_CONFIG_DIR` | `~/.config/blender-mcp` | Config/token/runtime dir; must be under `$HOME` for Flatpak. |
| `BLENDER_MCP_ADDONS_DIR` | `~/.var/app/org.blender.Blender/config/blender/5.3/scripts/addons` | Where `install-bridge` copies the add-on. |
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

- Tested only with Blender 5.3.0 Flatpak on Linux/Wayland/X11. Add-on install
  path is version-specific (`config/blender/5.3/scripts/addons`); use
  `BLENDER_MCP_ADDONS_DIR` for other versions.
- A live render or export blocks Blender's main thread and therefore the UI
  until it finishes (the bridge processes one request at a time on the main
  thread).
- `blender_execute_python` marks the file dirty conservatively even if the code
  only read data, so opening another file afterwards needs a save or
  `discard_unsaved=true`.
- One managed headless session per MCP server process; fixed runtime file names
  mean two server processes sharing a config directory can race for the
  headless slot. Use separate `BLENDER_MCP_CONFIG_DIR` values for concurrency.
- Live bridge edits via Python may not be recorded in Blender's Undo/Redo stack.
