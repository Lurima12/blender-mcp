# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); code versions use
SemVer and documentation/checkpoint entries use ISO dates.

## [Unreleased]

### Documentation
- 2026-12-30: Owner deferred B-5 (Blender 4.x compatibility) until further
  notice; status updated to deferred in PROGRESS (STATE, milestone M6, K8,
  known issues, backlog), docs/DEVELOPMENT, INTERFACE, ARCHITECTURE, and README.
  No code changes; Blender 5.3 remains the supported version.
- 2026-12-29: Recorded the remaining limitations and the 2026-12-30 backlog
  (B-1 worker snapshots/read-only paths, B-2 undo/redo coverage, B-3 multiple
  live Blenders, B-4 python dirty flag, B-5 Blender 4.x, B-6 worker
  timeout/crash cleanup) in `PROGRESS.md`, `docs/DEVELOPMENT.md`, and the README;
  removed a stale 0.2.0 known-issue line about missing undo. No code changes.

## [0.4.0] - 2026-12-30

### Added (2026-12-30 backlog, CR-3)
- **B-1 read-only/relative assets + synchronous fallback:** `file.snapshot` uses
  `save_as_mainfile(copy=True, relative_remap=True)`. Manual Blender probe with
  a relative image (`//tex.png`) in a read-only folder and a snapshot elsewhere
  produced `//../proj/tex.png` resolving to the original file. New
  `execution="worker"|"main_thread"` on `blender_render_image` and
  `blender_export_scene`; `main_thread` runs synchronously in the live GUI
  (blocks UI, result `execution: "main_thread"`), both paths covered in the live
  integration test.
- **B-2 undo/redo coverage:** live integration test verifies undo and redo
  (through `blender_execute_python(read_only=True)` helpers so the helper does
  not add an undo step) for object add/delete/update and material create/assign;
  bridge stays live. Each tool call remains one undo step.
- **B-3 multiple live Blender windows:** add-on writes `live-<pid>.json` plus
  legacy `live.json`; host reads per-pid files first, pings all, selects via
  `BLENDER_MCP_LIVE_FILE` (`--live-file`) matching the resolved filepath, or
  raises `multiple_live_sessions` with `details.files/ports`. `doctor` lists all
  instances. Unit test covers two live servers, ambiguity, selection, stale
  files, and legacy suppression; single live GUI test still passes.
- **B-4 read-only Python flag:** `blender_execute_python(..., read_only=false)`;
  `read_only=true` skips dirty marking and live undo push, returns
  `read_only: true`. Verified in headless and live tests (clean session stays
  clean; default still marks dirty).
- **B-6 worker timeout cleanup test:** live test calls worker render with
  `timeout_seconds=1`, gets `render_timed_out`, bridge still answers state, and
  no snapshot/job/result files remain in project or config worker dirs.
- Tests: 14 unit + 4 integration (18 total), all passing on 2026-12-30.

### Release (2026-12-30)
- GitHub release `v0.4.0` with `blender-mcp.mcpb`, wheel, sdist:
  https://github.com/Lurima12/blender-mcp/releases/tag/v0.4.0
- Clean uvx/pipx installs print `blender-mcp 0.4.0`; unpacked `.mcpb` entry
  prints 0.4.0; CI run 52664203158 (Python 3.12, 14 unit tests + ruff + gate)
  passed on code commit `b3e1e1e`.

### Known limitations (0.4.0)
- **B-5 (open at release; deferred by owner on 2026-12-30):** Blender 4.x is
  still unverified (only 5.3.0 Flatpak/native tested). Dynamic path/runtime selection is version-agnostic, but action APIs
  and exporter keywords were only exercised on 5.3.
- Multi-window live selection is unit-tested, not live-GUI-tested with two
  Blender windows. Background workers still use a second Blender process (extra
  RAM/GPU); the read-only relative-asset remap was verified by manual probe plus
  the synchronous fallback test, not a textured live-worker integration test.

## [0.3.0] - 2026-12-29

### Added (Gelombang 2–3, CR-2)
- **Live undo steps:** `_push_undo(label)` calls `bpy.ops.ed.undo_push("MCP: ...")`
  after live scene create, object add/update/delete, material create/assign,
  render settings, and non-empty Python execution. Live integration test adds
  `UndoTemp`, triggers `bpy.ops.ed.undo()` via `blender_execute_python`, confirms
  the object is reverted, and continues with the bridge alive. Headless/worker
  modes do not push undo steps.
- **Backup snapshots:** new tool `blender_backup_file(label?)` uses the existing
  `file.snapshot` (`save_as_mainfile(copy=True)`) to save the current in-memory
  session, including unsaved edits, to `<config>/backups/files/<stem>-<UTC>[-label].blend`
  mode `0600` without changing the open file or dirty state. Verified for live
  unsaved sessions and headless sessions in the integration suite.
- **Headless session isolation:** each managed headless process gets a random id
  and uses `headless-<id>.token` / `.port` / `.ready`, passed via
  `BLENDER_MCP_HEADLESS_ID`; `headless_main.py` supports session and legacy fixed
  names. Integration test runs two `BackendManager`s on one config dir with
  independent scenes and confirms closing one leaves the other running. Doctor
  scans `headless*.ready`.
- **Save dirty fix:** `file.save` now reports `dirty: false` explicitly; Blender's
  `bpy.data.is_dirty` can lag a tick after `save_as_mainfile` inside a timer
  callback while the state reads clean on the next tick.
- Tests: 13 unit + 4 integration (17 total), all passing. Live integration test
  now covers undo, backups, background worker responsiveness, live re-open, and
  fallback.

### Release (2026-12-29)
- GitHub release `v0.3.0` with `blender-mcp.mcpb`, wheel, and sdist:
  https://github.com/Lurima12/blender-mcp/releases/tag/v0.3.0
- Clean uvx/pipx installs print `blender-mcp 0.3.0`; unpacked `.mcpb` entry
  prints 0.3.0; CI run 52551146965 (Python 3.12, 13 unit tests + ruff + gate)
  passed on code commit `ca0fd7e`.

### Known limitations (0.3.0)
- Undo is per bridge call; arbitrary Python or external side effects (files,
  exports) are not fully represented in Blender's undo stack. Use backups/git for
  critical work.
- Live discovery (`live.json`) is single-instance per config dir even though
  headless sessions are isolated.
- Background render/export workers still use a second Blender process (extra
  RAM/GPU); read-only source folders move the snapshot into the config dir.

## [0.2.0] - 2026-12-29

### Added
- **Native Blender support (CR-1):** `BLENDER_MCP_RUNTIME=auto|flatpak|native` and
  `--runtime` on `serve`, `doctor`, `install-bridge`. `auto` uses Flatpak when
  installed, otherwise native `blender` on PATH; `BLENDER_MCP_BLENDER_CMD` stays
  the highest-priority custom command. Flatpak-only rules (`--env`, path
  visibility, `flatpak ps` running check) now depend on the selected runtime.
- **Dynamic add-on path detection (CR-1):** `blender_paths.py` asks the selected
  Blender (Flatpak or native, any version) for `bpy.utils.user_resource('SCRIPTS')`
  and derives `<scripts>/addons`; caches to `blender_paths.json` and falls back to
  the cache when Blender is unavailable. Installer and doctor no longer hardcode
  Blender 5.3 paths; `BLENDER_MCP_ADDONS_DIR` remains an override.
- **Background worker for live render/export (CR-1):** live render and export no
  longer block Blender's UI or the bridge. Main thread action `file.snapshot`
  applies render settings (marking dirty) and writes a temporary copy with
  `save_as_mainfile(copy=True)` while preserving the open file and dirty state,
  returning selected object names. The host launches
  `blender -b --factory-startup <snapshot> --python worker_main.py -- <job>` so
  the worker cannot load the bridge add-on (avoiding duplicate `live.json`
  takeover); it reuses `BlenderActions`, re-selects live selection for
  `selected_only`, verifies output, and cleans up snapshot/job/result files.
  Live results report `background_worker: true`, `execution: "background_worker"`,
  and `snapshot_used: true`.
- `doctor` reports runtime kind/label and dynamic add-on detection source/error.
- Tests: 13 unit + 3 integration (16 total). New unit tests cover runtime
  selection and path parser; new integration test verifies real dynamic path
  detection; the live GUI test runs render in a thread while calling
  `blender_get_state` in a loop (< 1 s each) and checks settings persistence.

### Release (2026-12-29)
- GitHub release `v0.2.0` with `blender-mcp.mcpb`, wheel, and sdist:
  https://github.com/Lurima12/blender-mcp/releases/tag/v0.2.0
- Clean uvx/pipx installs print `blender-mcp 0.2.0`; CI run 52538074121 (Python
  3.12, 13 unit tests + ruff + gate) passed on code commit `19f2aae`.

### Verified (2026-12-29)
- Real native Blender 5.3.0 Linux x64 from download.blender.org with isolated
  `BLENDER_USER_CONFIG`/`BLENDER_USER_SCRIPTS`: runtime `native`, dynamic path
  `.../scripts/addons` detected and cached, auto-enable succeeded, live GUI
  create/edit/material, background-worker Cycles render + GLB export succeeded,
  bridge stayed live, explicit-live error + headless fallback reopened saved file.

### Known limitations (0.2.0)
- Background workers use a second Blender process (extra RAM/GPU); a read-only
  source folder puts the snapshot in the server config folder, where relative
  asset paths may resolve differently. Full undo integration and GDScript/Python
  error capture remain Gelombang 2 items.

## [0.1.0] - 2026-12-29

### Added
- 2026-12-29: Initial spec pack (`AGENTS.md`, `INTERFACE.md`, `ARCHITECTURE.md`,
  `CRITERIA.md`, `PROGRESS.md`, `CHANGELOG.md`, MIT license, `.gitignore`).
- 2026-12-29: `scripts/checkpoint.py` documentation, secret, and commit gate.
- 2026-12-29: Private GitHub repository `Lurima12/blender-mcp` created (M0).

### Added (M1–M2, 2026-12-29)
- Python package `blender_mcp` (Python ≥3.11, `mcp>=2.4.1,<3`) with entry point
  `blender-mcp`; `serve` (stdio or Streamable HTTP), `install-bridge`, `doctor`.
- 17 typed `blender_*` tools, `backend="auto" | "live" | "headless"` on every
  tool, live-first auto resolution with headless fallback, and
  `blender_execute_python` fallback.
- Live Blender add-on `blender_mcp_bridge` (persistent timer, socket thread +
  main-thread queue) and headless `headless_main.py` sharing `actions.py` and
  `server.py`. Live `file.open` works across file loads (persistent timer).
- Typed tools for scenes, objects (MESH primitives, CAMERA, LIGHT, EMPTY),
  materials, PNG rendering (EEVEE/Cycles/Workbench), export (GLB/glTF/FBX/OBJ/
  STL), file open/save with dirty-state protection, and Python execution with
  stdout/stderr capture.
- Bridge-level dirty tracking plus `bpy.data.is_dirty`; unsaved changes are
  never discarded without `discard_unsaved=true`.
- `blender-mcp install-bridge` copies the add-on with backup, creates a 0600
  live token, and auto-enables the add-on in preferences when Blender is closed;
  when Blender is running it prints the manual enable/restart step.
- Streamable HTTP transport with constant-time bearer check, 401 before MCP,
  DNS-rebinding Host/Origin validation, auto-generated 0600 token, opt-in
  non-loopback bind (`--allow-remote`, `--allowed-host`).
- Tests: 12 unit + 2 real Flatpak integration tests (headless full workflow;
  live GUI workflow with live render/export/file reopen, then explicit-live
  failure and automatic headless fallback). `ruff check` clean.
- End-user README, `docs/TOOLS.md`, `docs/DEVELOPMENT.md`, issue templates,
  CI workflow, `manifest.json` + `server.py` MCPB `uv` runtime bundle,
  `scripts/build-dist.sh`, `scripts/clean-install-check.sh`.

### Changed (2026-12-29, owner priority)
- Live mode is explicitly prioritized: `auto` probes and uses the live add-on
  bridge first; the default installer path enables the add-on so opening
  Blender is enough; live render/export/file switching are covered by tests.
  Headless remains the automatic fallback.

### Added (M3, 2026-12-29)
- GitHub release `v0.1.0` with `blender-mcp.mcpb`, wheel, and sdist:
  https://github.com/Lurima12/blender-mcp/releases/tag/v0.1.0
- Clean-install and bundle verification: GitHub `uvx`/`pipx` installs, clean
  `uvx` MCP stdio end-to-end workflow, unpacked MCPB entry end-to-end workflow.
- CI fixes: `uv venv --clear` because the uv setup action pre-creates `.venv`;
  fake-bridge test event renamed from `_stop` to `_stop_event` so it does not
  shadow `threading.Thread._stop` on Python 3.12.

### Fixed during M1–M2
- `_RestrictData` during add-on registration at Blender startup.
- Global/function name collision in the add-on config-dir helper.
- `data.materials` iteration in object summaries (it yields Materials, not slots).
- Stale `dimensions` after scale updates (view-layer update before summary).
