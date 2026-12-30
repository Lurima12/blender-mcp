# PROGRESS.md — blender-mcp

```
STATE
milestone:      v0.4.0 shipped (B-1–B-4, B-6 done; B-5 deferred)  updated: 2026-12-30  by: agent
done:           relative_remap + main_thread fallback; undo/redo add/delete/update/material; multi-live discovery + selector; read_only Python; timeout cleanup test; 18 tests; clean uvx/pipx; release v0.4.0; CI green
in flight:      none
next:           none — no active backlog; B-5 (Blender 4.x) postponed by owner on 2026-12-30 (revisit only when requested)
blocked by:     none
```

## Summary

MCP server for Blender 5.3 (Flatpak or native Linux build): typed tools plus Python fallback, headless
and live add-on backends, stdio and authenticated Streamable HTTP,
`uvx`/`pipx`/`.mcpb` packaging, user README, docs, issue templates, and private
GitHub repository `Lurima12/blender-mcp`.

## Milestones

| ID | Outcome | Status |
|---|---|---|
| M0 | Spec pack, local repo, private GitHub repo, initial checkpoint | done 2026-12-29 (`checkpoint-v0.0.1`) |
| M1 | Python package + MCP server (stdio, HTTP auth) + unit tests, no app bridge yet | done 2026-12-29 (`checkpoint-v0.1.0-rc.1`) |
| M2 | Blender add-on/headless bridge + tools + real-app headless/live tests + installer/doctor | done 2026-12-29 (same checkpoint) |
| M3 | `.mcpb`, README/docs, issue templates, CI, clean-install + release verification | done 2026-12-29 (`checkpoint-v0.1.0`; [release v0.1.0](https://github.com/Lurima12/blender-mcp/releases/tag/v0.1.0)) |
| M4 | v0.2.0: Flatpak + native runtime, dynamic add-on path, background live worker | done 2026-12-29 (`checkpoint-v0.2.0`; [release v0.2.0](https://github.com/Lurima12/blender-mcp/releases/tag/v0.2.0)) |
| M5 | v0.3.0: live undo steps, backup snapshots, headless session isolation, save dirty fix | done 2026-12-29 (`checkpoint-v0.3.0`; [release v0.3.0](https://github.com/Lurima12/blender-mcp/releases/tag/v0.3.0)) |
| M6 | v0.4.0: B-1 relative-remap + main_thread fallback, B-2 undo/redo coverage, B-3 multi live window, B-4 read_only Python, B-6 timeout cleanup test | done 2026-12-30 (`checkpoint-v0.4.0`; [release v0.4.0](https://github.com/Lurima12/blender-mcp/releases/tag/v0.4.0)); **B-5 Blender 4.x deferred by owner (2026-12-30)** |

## Key decisions

| ID | Decision | Source |
|---|---|---|
| K1 | Python 3.11+ with MCP SDK 2.x (`mcp>=2.4.1,<3`); SDK 2.4.1 requires 3.11+ (verified). | Owner, 2026-12-29 |
| K2 | Private repos `Lurima12/godot-mcp` and `Lurima12/blender-mcp`; local copies in owner workspace. | Owner, 2026-12-29 |
| K3 | Installer installs bridge files with backups; remaining enable/restart step printed. | Owner, 2026-12-29 |
| K4 | MIT license. | Owner, 2026-12-29 |
| K5 | `auto` backend: live when reachable, otherwise headless. | Owner, 2026-12-29 |
| K6 | Tightened docs + checkpoint rule at every milestone and around risky operations. | Owner, 2026-12-29 |
| K7 | Test files live under `~/.cache/blender-mcp-tests/` instead of `/tmp`, because Flatpak apps cannot see host `/tmp`. | Agent, 2026-12-29 |
| K8 | B-5 (Blender 4.x compatibility) is postponed; Blender 5.3 remains the supported/tested version for now. Reopen only when the owner asks. | Owner, 2026-12-30 |

## File map

- `AGENTS.md`, `INTERFACE.md`, `ARCHITECTURE.md`, `CRITERIA.md` — spec pack.
- `PROGRESS.md`, `CHANGELOG.md` — state and history; updated every checkpoint.
- `src/blender_mcp/` — CLI, MCPServer tools, HTTP auth, bridges/backends, installer, doctor.
- `src/blender_mcp/addon/blender_mcp_bridge/` — `__init__.py`, `server.py`, `actions.py`; `addon/headless_main.py`.
- `tests/unit/` — config/paths, fake bridge, HTTP auth, file installer, stdio.
- `tests/integration/test_blender_real.py` — real Flatpak headless + live GUI tests.
- `scripts/` — `checkpoint.py`, `build-dist.sh`, `clean-install-check.sh`.
- `docs/`, `.github/`, `manifest.json`, `server.py`, `.mcpbignore` — user docs, issue templates, CI, MCPB bundle.

## Verification log

| Date | Check | Command | Result |
|---|---|---|---|
| 2026-12-29 | App version | `flatpak run --command=blender org.blender.Blender --version` | Blender 5.3.0 |
| 2026-12-29 | Bundled Python | `blender -b --python-expr "import sys; print(sys.version)"` | 3.13.13 |
| 2026-12-29 | User add-ons path | `bpy.utils.user_resource('SCRIPTS')` | `~/.var/app/org.blender.Blender/config/blender/5.3/scripts` |
| 2026-12-29 | Export ops | `dir(bpy.ops.export_scene)`, `dir(bpy.ops.wm)` | `export_scene.gltf`, `export_scene.fbx`, `wm.obj_export`, `wm.stl_export` present |
| 2026-12-29 | Engine assignment | `scene.render.engine='CYCLES'` in `-b` | accepted; enum lists only `BLENDER_EEVEE` |
| 2026-12-29 | MCP SDK version | `pip index versions mcp`; venv import check | 2.4.1 latest; Python >=3.11; `MCPServer` API |
| 2026-12-29 | GitHub auth | `gh auth status` | Logged in as Lurima12, scopes gist, read:org, repo, workflow |
| 2026-12-29 | Blender probes | `blender -b --factory-startup --python probe.py` | window exists; scene switching works; all 10 mesh primitives; Cycles/Workbench/EEVEE and GLB/glTF/FBX/OBJ/STL exporters work; EEVEE first render ~19 s, Cycles 160×120/4 samples <2 s |
| 2026-12-29 | Add-on auto-enable | `blender-mcp install-bridge` in isolated profile | add-on copied, `BLENDER_MCP_ADDON_ENABLED=True`, `userpref.blend` written |
| 2026-12-29 | Live GUI via MCP + API | `test_live_gui_and_auto_fallback` | live state/create/objects/materials/python/render/export/save + file reopen passed; after Blender stop: explicit live error, auto headless fallback on saved file passed |
| 2026-12-29 | Headless full workflow | `test_headless_full_workflow` | scene/objects/materials/python/render PNG/exports all 5 formats/save+copy/dirty guard/reopen/delete/scene switch passed |
| 2026-12-29 | Lint | `.venv/bin/ruff check src tests scripts` | All checks passed |
| 2026-12-29 | MCPB | `bash scripts/build-dist.sh`; `mcpb unpack`; `uv run ... server.py --version` | manifest valid; 64K bundle (29 files) packed; unpacked entry prints `blender-mcp 0.1.0` |
| 2026-12-29 | MCPB e2e (headless) | MCP stdio via `uv run --directory <unpacked> server.py` | state, scene, cube, camera, light, save, Cycles render 160×120, Python all passed from bundle |
| 2026-12-29 | Clean uvx e2e (GitHub) | `uvx --from git+https://github.com/Lurima12/blender-mcp.git blender-mcp` via MCP stdio | 17 tools; state/create scene/cube/material/python/save/Cycles render/GLB export passed from clean uv cache |
| 2026-12-29 | Clean install (GitHub) | `bash scripts/clean-install-check.sh` at `b871e00` | clean uvx cache + clean pipx venv both print `blender-mcp 0.1.0` |
| 2026-12-29 | Release v0.1.0 | `gh release create v0.1.0 dist/*` | assets: `blender-mcp.mcpb` (65,553 B), wheel (47,880 B), sdist (58,725 B) at https://github.com/Lurima12/blender-mcp/releases/tag/v0.1.0 |
| 2026-12-29 | GitHub Actions CI | run 52518295376 on code commit `079a50b` | success (ruff, checkpoint gate, 12 unit tests on Python 3.12) |
| 2026-12-29 | Dynamic add-on path (CR-1) | `blender-mcp doctor` (default config) + `test_dynamic_addon_path_detection` | detected Flatpak add-ons dir at `.../blender/5.3/scripts/addons`, source `detected`, cached to `blender_paths.json` |
| 2026-12-29 | Background worker (CR-1) | live integration test + manual probe | live render/export `background_worker: true`, bridge state calls < 1 s during render, settings persisted (CYCLES, LiveCam, 160×120), live stayed alive after jobs |
| 2026-12-29 | Native runtime (CR-1) | official Blender 5.3.0 Linux x64, isolated profile, `BLENDER_MCP_RUNTIME=native` | dynamic path detected `.../scripts/addons`, auto-enable OK, live GUI edits, worker Cycles render 160×120 + GLB export, fallback headless reopened `.blend` with material/dimensions |
| 2026-12-29 | Full suite 0.2.0 | `.venv/bin/python -m pytest tests/unit tests/integration -q` | 16 passed in 47.54 s; ruff clean |
| 2026-12-29 | Clean install 0.2.0 | `scripts/clean-install-check.sh` at `19f2aae` | clean uvx cache + pipx venv print `blender-mcp 0.2.0` |
| 2026-12-29 | Release v0.2.0 | `gh release create v0.2.0 dist/*` | `blender-mcp.mcpb`, `blender_mcp-0.2.0-py3-none-any.whl`, sdist at https://github.com/Lurima12/blender-mcp/releases/tag/v0.2.0 |
| 2026-12-29 | GitHub Actions CI 0.2.0 | run 52538074121 on code commit `19f2aae` | success (ruff, checkpoint gate, 13 unit tests on Python 3.12) |
| 2026-12-29 | Live undo + backup (CR-2) | live integration test | `UndoTemp` reverted by `bpy.ops.ed.undo()` (FINISHED), bridge stayed live; backup `.blend` saved under `backups/files` from unsaved live session; headless backup also created |
| 2026-12-29 | Headless isolation (CR-2) | integration test `test_two_headless_sessions_share_one_config_dir` | two `headless-<id>.ready` files, independent scenes A/B, closing first left second alive and its ready file intact |
| 2026-12-29 | Full suite 0.3.0 | `.venv/bin/python -m pytest tests/unit tests/integration -q` | 17 passed in 62.13 s; ruff clean |
| 2026-12-30 | B-1 relative remap probe | Blender `-b` probe: relative `//tex.png` in read-only folder, snapshot in other dir | snapshot image path `//../proj/tex.png` resolves to original existing file; main_thread render/export tested in live suite |
| 2026-12-30 | B-2 undo/redo coverage | live integration test with `read_only=true` undo/redo helpers | add, delete, update, material create, material assign all undo and redo; bridge stays live |
| 2026-12-30 | B-3 multi live windows | unit `test_multiple_live_sessions_discovery_and_selection` + live test | two fake windows discovered; ambiguity → `multiple_live_sessions`; selector picks file; legacy ignored; live single-window test still passes |
| 2026-12-30 | B-4/B-6 | headless + live integration tests | read_only Python leaves session clean, default marks dirty; 1 s worker timeout → `render_timed_out`, no leftover snapshot/job/result, bridge live |
| 2026-12-30 | Full suite 0.4.0 | `.venv/bin/python -m pytest tests/unit tests/integration -q` | 18 passed in 62.70 s; ruff clean |
| 2026-12-30 | Clean install 0.4.0 | `scripts/clean-install-check.sh` at `b3e1e1e` | clean uvx + pipx print `blender-mcp 0.4.0`; unpacked `.mcpb` entry prints 0.4.0 |
| 2026-12-30 | Release v0.4.0 | `gh release create v0.4.0 dist/*` | `.mcpb`, wheel 0.4.0, sdist at https://github.com/Lurima12/blender-mcp/releases/tag/v0.4.0 |
| 2026-12-30 | GitHub Actions CI 0.4.0 | run 52664203158 on code commit `b3e1e1e` | success (ruff, checkpoint gate, 14 unit tests on Python 3.12) |
| 2026-12-29 | Clean install 0.3.0 | `scripts/clean-install-check.sh` at `ca0fd7e` | clean uvx cache + pipx venv print `blender-mcp 0.3.0`; unpacked `.mcpb` entry prints 0.3.0 |
| 2026-12-29 | Release v0.3.0 | `gh release create v0.3.0 dist/*` | `blender-mcp.mcpb`, `blender_mcp-0.3.0-py3-none-any.whl`, sdist at https://github.com/Lurima12/blender-mcp/releases/tag/v0.3.0 |
| 2026-12-29 | GitHub Actions CI 0.3.0 | run 52551146965 on code commit `ca0fd7e` | success (ruff, checkpoint gate, 13 unit tests on Python 3.12) |

## Assumptions

| ID | Assumption | Must confirm by |
|---|---|---|
| A1 | Config dir readable/writable inside Flatpak via `--env=BLENDER_MCP_CONFIG_DIR` (confirmed by headless + live tests). | confirmed 2026-12-29 |
| A2 | Flatpak Blender enables a legacy add-on under `scripts/addons` and saves preferences (confirmed using isolated `BLENDER_USER_CONFIG`/`BLENDER_USER_SCRIPTS` profile). | confirmed 2026-12-29 |
| A3 | Render engines work headlessly under Flatpak. All three do; Cycles is the fast, reliable test engine. | confirmed 2026-12-29 |
| A4 | Live `wm.open_mainfile` keeps the persistent timer alive. Confirmed by live reopen test. | confirmed 2026-12-29 |

## Open questions

None blocking. Future decisions `D1..D4` are tracked in `ARCHITECTURE.md`.

## Known issues (0.4.0)

- **B-5 deferred (owner, 2026-12-30):** Blender 4.x compatibility is postponed
  until further notice; only 5.3.0 Flatpak/native are tested and documented as
  the supported version.
- Two-window live Blender selection (`live-<pid>.json` + `BLENDER_MCP_LIVE_FILE`)
  is unit-tested, not live-GUI-tested with two windows.
- Background render/export uses a second Blender process (extra RAM/GPU);
  `execution="main_thread"` is a blocking fallback. Read-only relative-asset
  remap (`relative_remap=True`) was verified by manual Blender probe, not an
  automated textured live-worker integration test.
- Undo steps cover bridge calls; arbitrary Python/external side effects are not
  fully represented. `read_only=true` Python skips dirty/undo; default remains
  conservative.

## Backlog — 2026-12-30 (B-1–B-4, B-6 completed; B-5 deferred)

B-1, B-2, B-3, B-4, and B-6 were implemented and verified on 2026-12-30; B-5
(Blender 4.x compatibility) is **deferred by owner decision on 2026-12-30**
(K8) and is not active work. Details are kept as design notes in
`docs/DEVELOPMENT.md#backlog-completed-on-2026-12-30-v040`.

| ID | Limitation to fix | Approach / files | Done when |
|---|---|---|---|
| B-1 | Worker snapshot in read-only/unsaved cases can break relative asset paths; worker uses extra RAM/GPU. | Choose snapshot strategy carefully: inspect `bpy.utils.blend_paths(absolute=True)` / external dependencies and copy or remap relative assets, or allow an explicit snapshot dir; document/offer a synchronous fallback (`execution="main_thread"`) for critical relative assets. Files: `operations.py`, `actions.py`, `worker_main.py`, tests, docs. | Live background render/export from a read-only source folder with a relative texture/library still produces correct output; an explicit fallback exists and is tested. |
| B-2 | Undo/redo coverage is only tested for object add; other operations and ordering unverified. | Add live integration coverage for undo/redo of object update/delete, material create/assign, scene create, render settings, and Python step; verify one step per call and Ctrl+Z order; fix any operator that needs different context. Files: `actions.py`, tests, docs. | Automated live test exercises each mutating tool with undo (and redo where supported) and the bridge stays alive. |
| B-3 | Live discovery is one `live.json` per config dir. | Extend live add-on discovery to multiple Blender GUI instances (per-pid/port discovery files or registry with filepath selector) or explicit selection error; keep token in `live.token` with mode 0600. Files: addon `__init__.py`, `bridge.py`, `backends.py`, tests, docs. | Two live Blender GUIs sharing one config dir are both discoverable/selectable, or addressed by an explicit documented selector without racing. |
| B-4 | `blender_execute_python` conservatively marks the file dirty even for read-only code. | Add an optional explicit parameter (for example `mark_dirty: bool | None` or `read_only: bool = false`) while keeping the safe default; update tool schema/docs/tests. Files: `actions.py`, `server.py`, `docs/TOOLS.md`. | A read-only call can leave the dirty flag unchanged when explicitly declared; default stays conservative; tests cover both. |
| B-5 (deferred 2026-12-30) | Only Blender 5.3 is verified. | Test dynamic path detection, add-on enable, headless bridge, and live bridge on current Blender 4.2 LTS/4.5 if available; adapt any API differences (e.g. `undo_push`, geometry ops, preview settings). Files: `config.py`, `blender_paths.py`, add-on, tests, docs. | At least one 4.x version passes the headless and live integration suites, or exact incompatibilities are documented. |
| B-6 | Worker timeout/crash cleanup not covered by tests. | Add a unit/integration test that forces a worker timeout or crash and verifies the child process is stopped and `.mcp-snapshot-*.blend`, job, and result files are removed; verify the live bridge stays alive. Files: `operations.py`, tests. | Timeout/crash test passes with no leftover temp files or worker processes and live bridge still answers state. |

## Measurements

| Item | Value | Date |
|---|---|---|
| Headless bridge ready time | 3.118 s (first MCP stdio e2e run, factory startup) | 2026-12-29 |
| Render 160×120, Cycles 4 samples | 0.67–0.92 s, valid PNG | 2026-12-29 |
| Render 160×120, EEVEE first run / Workbench | 19.23 s (shader compile) / 1.2 s | 2026-12-29 |
| Unit tests | 12 passed in ~8 s | 2026-12-29 |
| Integration tests | 2 passed in 28.23 s (real Flatpak, live GUI window) | 2026-12-29 |
| Full suite 0.1.0 | 14 passed in 36.43 s | 2026-12-29 |
| Full suite 0.2.0 | 16 passed in 47.54 s | 2026-12-29 |
| Export tests | GLB 3.7 KB, glTF+bin, FBX ~31 KB, OBJ ~1 KB, STL ~0.7 KB; all exit FINISHED | 2026-12-29 |

## Credits

Built for the owner by OpenCode. Blender is GPL-licensed; this repository ships
no Blender binaries. The bridge add-on is an independent MIT-licensed add-on.
