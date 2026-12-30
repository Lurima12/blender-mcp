# CRITERIA.md — what "good enough" means

Thresholds defined by the brief; measurements are recorded in `PROGRESS.md`
under `Measurements` with date and command. Unknown numbers stay `TBD` until
measured.

## Quality bar

| Check | Limit / criterion |
|---|---|
| C1 Install | `uvx --from git+... blender-mcp --version` and `pipx install git+...` succeed from a clean cache/venv and print `blender-mcp 0.4.0`. |
| C2 MCP stdio | Official MCP client lists ≥ 15 `blender_*` tools and calls `blender_get_state` over stdio. |
| C3 MCP HTTP | Streamable HTTP at `/mcp` works with bearer token; missing/wrong token returns HTTP 401 without reaching tools; default bind is `127.0.0.1`. |
| C4 Security files | `live.token`, `headless.token`, `http.token` are created with mode `0600`; discovery JSON contains no token; logs tested contain no token. |
| C5 Headless live test | Against Flatpak Blender 5.3: start session, create scene, add mesh/camera/light, update object, create/assign material, save `.blend`, render PNG, export glTF/GLB/FBX/OBJ/STL, execute Python, dirty guard/open, reopen file. |
| C6 Live GUI test | Against a running Blender 5.3 Flatpak GUI with the installed add-on: state ping, add/update/delete object, create/assign material, execute Python, save (under a throwaway `.blend`), auto mode prefers live, live render/export through the background worker, file reopen, fallback headless. |
| C7 Fallback | Killing/closing the live Blender makes `auto` fall back to headless; explicit `live` returns an error mentioning how to start it. |
| C8 Docs | README contains the seven sections in the required order; tool list lives in `docs/TOOLS.md`; issue templates exist. |
| C9 Checkpoint hygiene | Every milestone commit updates `PROGRESS.md` STATE, `CHANGELOG.md`, touched docs, and passes `scripts/checkpoint.py --check-only`; verified milestones are tagged. |
| C10 Secrets | Tracked files and full git history pass secret/path scan; no `.env`, token, key, or absolute owner home path. |
| C11 MCPB | `mcpb validate manifest.json` passes and `mcpb pack` produces an installable archive whose extracted entry point starts with `uv run`. |
| C12 Repo hygiene | Private GitHub repo `Lurima12/blender-mcp`, MIT license, `.gitignore`, CI workflow for unit tests and secret scan. |
| C13 Native runtime + dynamic path (CR-1) | Unit tests cover runtime selection (auto Flatpak-first, native fallback, forced flatpak/native, custom command, missing binary errors); integration test detects the add-ons dir from real Blender and caches it; real native Blender 5.3 run verified with isolated profile: dynamic path, auto-enable, live GUI, worker render/export, headless fallback. |
| C14 Background worker (CR-1) | Live render and export results carry `background_worker: true` / `execution: "background_worker"`; integration test calls `blender_get_state` repeatedly in another thread while a live render runs and every call answers in < 1 s on the live backend; live render settings persist on the original scene; temp snapshot/job/result files cleaned; worker uses `--factory-startup` (verified bridge stays alive, `live.json` intact). Headless still renders/exports synchronously. |
| C16 2026-12-30 backlog (CR-3) | Live test verifies undo AND redo for object add/delete/update and material create/assign (using `read_only=true` Python helpers); `read_only=true` leaves a clean session clean in headless and live while default Python marks dirty; worker timeout (1 s) returns `render_timed_out`, bridge stays live, no snapshot/job/result leftovers; `execution="main_thread"` render+export succeed in live GUI; relative-remap snapshot probe with read-only project confirms relative image path resolves to original file; unit test covers multiple live sessions/ambiguity/selection; 14 unit + 4 integration = 18 tests pass. |
| C15 Gelombang 2–3 (CR-2) | Live integration test adds `UndoTemp`, triggers `bpy.ops.ed.undo()` via Python, confirms the object is reverted and the bridge stays live; `save_file` reports `dirty: false`; `blender_backup_file` creates a real `.blend` snapshot under `backups/files` for both live (unsaved session) and headless; two BackendManagers sharing one config dir run independent `headless-<id>.ready` sessions, closing one leaves the other alive. |

## Rules that follow from the limits

- No tool may print or return a token or include it in a JSON result.
- No test may write into an existing user `.blend` file; integration files live
  under `~/.cache/blender-mcp-tests/` and are removed afterwards.
- Network listeners are `127.0.0.1` unless the user passes `--allow-remote`
  with an explicit allowed host; HTTP without auth is not a supported state.
- Startup of the headless bridge must become ready in ≤ 20 s on this machine
  (measure and adjust only with evidence).
- Render test uses a small 320×240 image with a bounded timeout (≤ 120 s).

## Measurement protocol

For each item record: date (ISO), command, result, and where the artifact is.
Unit tests run in a venv on every checkpoint. Integration tests run against the
real Flatpak apps at M2/M3 (Blender at M3) and before release. "Passed" in a
checkpoint report means the command was run and its output observed.

## Definition of Ready (before a milestone)

- Access to Flatpak Blender and a Wayland/X display for live GUI tests.
- Bridge files and throwaway project directory writable.
- Dependencies installable from PyPI/GitHub.

## Definition of Done (per milestone)

1. Code and add-on assets implement the milestone's rows in `INTERFACE.md`.
2. Unit tests pass; real-app integration tests for the milestone pass.
3. `PROGRESS.md` STATE + verification log, `CHANGELOG.md`, and all affected
   docs are updated and consistent.
4. Secret scan passes; no token/personal path is staged.
5. Checkpoint commit exists (`wip(...)` if any check is unverified), and an
   annotated tag is added when every criterion for that milestone passes.
