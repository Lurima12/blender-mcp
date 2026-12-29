# CRITERIA.md — what "good enough" means

Thresholds defined by the brief; measurements are recorded in `PROGRESS.md`
under `Measurements` with date and command. Unknown numbers stay `TBD` until
measured.

## Quality bar

| Check | Limit / criterion |
|---|---|
| C1 Install | `uvx --from git+... blender-mcp --version` and `pipx install git+...` succeed from a clean cache/venv and print `blender-mcp 0.1.0`. |
| C2 MCP stdio | Official MCP client lists ≥ 15 `blender_*` tools and calls `blender_get_state` over stdio. |
| C3 MCP HTTP | Streamable HTTP at `/mcp` works with bearer token; missing/wrong token returns HTTP 401 without reaching tools; default bind is `127.0.0.1`. |
| C4 Security files | `live.token`, `headless.token`, `http.token` are created with mode `0600`; discovery JSON contains no token; logs tested contain no token. |
| C5 Headless live test | Against Flatpak Blender 5.3: start session, create scene, add mesh/camera/light, update object, create/assign material, save `.blend`, render PNG, export GLB/OBJ, execute Python, reopen file. |
| C6 Live GUI test | Against a running Blender 5.3 Flatpak GUI with the installed add-on: state ping, add/update/delete object, create/assign material, execute Python, save (under a throwaway `.blend`), auto mode prefers live. |
| C7 Fallback | Killing/closing the live Blender makes `auto` fall back to headless; explicit `live` returns an error mentioning how to start it. |
| C8 Docs | README contains the seven sections in the required order; tool list lives in `docs/TOOLS.md`; issue templates exist. |
| C9 Checkpoint hygiene | Every milestone commit updates `PROGRESS.md` STATE, `CHANGELOG.md`, touched docs, and passes `scripts/checkpoint.py --check-only`; verified milestones are tagged. |
| C10 Secrets | Tracked files and full git history pass secret/path scan; no `.env`, token, key, or absolute owner home path. |
| C11 MCPB | `mcpb validate manifest.json` passes and `mcpb pack` produces an installable archive whose extracted entry point starts with `uv run`. |
| C12 Repo hygiene | Private GitHub repo `Lurima12/blender-mcp`, MIT license, `.gitignore`, CI workflow for unit tests and secret scan. |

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
