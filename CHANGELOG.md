# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); code versions use
SemVer and documentation/checkpoint entries use ISO dates.

## [Unreleased]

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
