# INTERFACE.md — what blender-mcp delivers

Status: approved brief, 2026-12-29; extended by CR-1 (native non-Flatpak runtime,
priority live, background live render/export, dynamic add-on path) and released
as v0.2.0. Facts marked **verified** were observed on the owner's machine.

## Change requests

- **CR-1 (owner, 2026-12-29):** support native Linux Blender/Godot builds as
  well as Flatpak; prioritize live mode; close Gelombang 1 limitations (Blender
  dynamic add-on path, background worker for live render/export). Approved with
  "Lanjutkan progress terinterupsi".
- **CR-2 (owner, 2026-12-29, "Lanjut sampai beres"):** close Gelombang 2–3: live
  undo steps for typed edits/Python, backup snapshot tool, and per-session
  headless file isolation. Released as v0.3.0.
- **CR-3 (owner, 2026-12-30):** complete the 2026-12-30 backlog — B-1 relative
  asset remap + synchronous live fallback, B-2 broader undo/redo coverage, B-3
  multiple live Blender discovery/selection, B-4 `read_only` Python flag, B-6
  worker timeout cleanup. B-5 (Blender 4.x) is deferred by the owner
  (2026-12-30). Released as v0.4.0.

## Audience and goal

End users of Blender who want an AI assistant to inspect and edit scenes,
create objects and materials, render images, export models, and run Python
through standard MCP. Clients include Claude, ChatGPT, Cursor, Grok, and any
other MCP-capable host.

## Verified environment

- Blender 5.3.0 (build 2026-11-10), Flatpak app `org.blender.Blender`,
  installation `system` (**verified**).
- The Flatpak has host filesystem access, so projects and bridge files under
  `$HOME` are visible; host `/tmp` is not (**verified** by permissions and
  equal sandbox behavior in the sibling Godot Flatpak; recheck in M3).
- Bundled Python is 3.13.13 (**verified**). Add-ons path is detected at runtime
  from the selected Blender via `bpy.utils.user_resource('SCRIPTS')` + `/addons`
  (Flatpak: `~/.var/app/org.blender.Blender/config/blender/5.3/scripts/addons`;
  native: e.g. `~/.config/blender/5.3/scripts/addons`), cached in
  `blender_paths.json`; `BLENDER_MCP_ADDONS_DIR` overrides.
- Official native Blender 5.3.0 Linux x64 from download.blender.org, run with
  `BLENDER_MCP_RUNTIME=native` and isolated `BLENDER_USER_CONFIG`/`BLENDER_USER_SCRIPTS`:
  dynamic path detection, auto-enable, live GUI edit, background-worker render
  and export, and headless fallback all verified (**2026-12-29**).
- Background (headless) Python execution works. `BLENDER_EEVEE` is the default
  engine; `CYCLES` is assignable and its add-on is enabled. Operators
  `export_scene.gltf`, `export_scene.fbx`, `wm.obj_export`, `wm.stl_export`
  exist (**verified**; arguments still to verify in M3).
- Python 3.14.4, `uv` 0.14.0, MCP Python SDK 2.4.1 (requires Python >= 3.11)
  (**verified** 2026-12-29).

## Modes

| Mode | How it runs | Use for |
|---|---|---|
| `headless` | Server launches a managed `blender -b --python <bridge>` process. State is in memory; `.blend` files persist. | Automation without a GUI. |
| `live` | Add-on in the running Blender GUI serves the bridge through a main-thread timer. | Editing the file the user has open. |
| `auto` | Default. Uses `live` when the live bridge answers a ping; otherwise starts or reuses the headless session. | Everyday use. |

Every tool takes `backend: "auto" | "live" | "headless" = "auto"`. Explicit
`live` fails with instructions when no add-on bridge answers. `auto` follows
the live bridge whenever it is reachable; the tools act on the file open in
that Blender session.

## Tools

All tools return a JSON object on success. Failures are MCP tool errors with a
stable `code` and a human-readable message. `backend` is accepted by every tool
and omitted from the rows below.

| Tool | Typed inputs (besides `backend`) | Result |
|---|---|---|
| `blender_get_state` | — | Resolved mode, Blender version, open file path, active scene, object count, dirty flag, live/headless status. |
| `blender_open_file` | `path`, `discard_unsaved=False` | Opens a `.blend` (live via `wm.open_mainfile`; headless restarts on the file). Refuses to discard unsaved changes unless allowed. |
| `blender_save_file` | `path?` | Saves the current file, or saves a copy to/at `path`. |
| `blender_backup_file` | `label?` | Snapshots the current in-memory session (including unsaved edits) to `<config>/backups/files/<stem>-<UTC timestamp>[-label].blend` using `save_as_mainfile(copy=True)`, without changing the open file or dirty state. Returns path, size, source file, scene, label. |
| `blender_list_scenes` | — | Scene names and active scene. |
| `blender_create_scene` | `name` | Creates and activates a new scene. |
| `blender_set_scene` | `name` | Makes an existing scene active. |
| `blender_list_objects` | `object_type?` | Objects in the active scene with type, transform, dimensions, materials, and render visibility. |
| `blender_get_object` | `name` | Full typed summary: transforms, data, camera/light fields, materials, modifiers, vertex/poly counts. |
| `blender_add_object` | `object_type="MESH"`, `name?`, `primitive?`, `location?`, `rotation_degrees?`, `scale?`, `material?`, `lens?`, `light_type?`, `energy?`, `light_color?` | Adds a mesh primitive, camera, light, or empty; returns its summary. |
| `blender_update_object` | `name`, `location?`, `rotation_degrees?`, `scale?`, `dimensions?`, `hide_render?`, `hide_viewport?`, `lens?`, `energy?`, `light_color?` | Updates provided fields only. |
| `blender_delete_object` | `name` | Removes an object and its data block when unused. |
| `blender_list_materials` | — | Material names with base color, metallic, roughness, alpha. |
| `blender_create_material` | `name`, `base_color=[0.8,0.8,0.8,1.0]`, `metallic=0.0`, `roughness=0.5`, `emission_color?`, `emission_strength=0.0`, `alpha=1.0` | Creates a Principled material and returns its summary. Colors use 0–1 RGBA tuples. |
| `blender_assign_material` | `object_name`, `material_name` | Assigns a material to the object's first slot (creating one if needed). |
| `blender_render_image` | `output_path`, `camera?`, `engine?`, `resolution_x?`, `resolution_y?`, `samples?`, `timeout_seconds=180`, `execution="worker"\|"main_thread"` | Sets the supplied render fields, renders the active scene to `output_path`. Live default `worker` snapshots with `relative_remap=True` (relative assets survive read-only source folders) and renders in a background `--factory-startup` worker (`background_worker: true`, `execution: "background_worker"`, `snapshot_used: true`), keeping UI/bridge responsive. `execution="main_thread"` renders synchronously in the live GUI (`execution: "main_thread"`). |
| `blender_export_scene` | `filepath`, `format="glb"`, `selected_only=False`, `apply_modifiers=True`, `timeout_seconds=120`, `execution="worker"\|"main_thread"` | Exports via glTF/GLB, FBX, OBJ, or STL. Live `worker` uses the same relative-remapped snapshot + background worker (selection names copied for `selected_only`), with timeout/crash cleanup; `execution="main_thread"` runs synchronously in the live GUI. |
| `blender_execute_python` | `code`, `timeout_seconds=30`, `read_only=false` | Runs Python fallback with `bpy`, `bmesh`, `mathutils`, `C` (context), `D` (data), captures stdout/stderr; an expression value or `result` variable is returned, plus `read_only`. Non-empty code marks dirty + pushes a live undo step unless `read_only=true`. |

Blender object names are used as identifiers; missing names return
`object_not_found`. Output paths may be absolute or `~`-relative; relative paths
resolve against the open `.blend` directory and fail with `relative_path_requires_saved_file`
when no file is saved. `blender_execute_python` has unrestricted `bpy` access;
it can do anything the Blender UI can, including deleting data or overwriting
files. Infinite loops hang the app and are the caller's responsibility.

## CLI and configuration

Entry point: `blender-mcp` (also `python -m blender_mcp`).

| Command | Behavior |
|---|---|
| `blender-mcp` / `blender-mcp serve` | MCP server over stdio (diagnostics to stderr only). |
| `blender-mcp serve [--live-file PATH] [--runtime ...] [--transport http ...]` | Streamable HTTP at `/mcp`, bearer auth required. Non-loopback hosts need `--allow-remote` and `--allowed-host`. `--live-file` selects one live Blender window when several share a config dir. |
| `blender-mcp install-bridge [--runtime auto\|flatpak\|native] [--no-enable]` | Detects the add-ons directory from the selected Blender (Flatpak or native), copies the add-on (backup on conflict), creates the live token, and enables the add-on through Blender when no Blender GUI is running; when one is running it prints the manual enable/restart step. |
| `blender-mcp doctor [--json] [--runtime ...]` | Reports runtime (Flatpak/native), version, detected add-on dir + enabled state, live reachability, token permissions. |

HTTP token source order: `--token-file` > `BLENDER_MCP_HTTP_TOKEN` >
`~/.config/blender-mcp/http.token` (created with mode `0600` when absent).

| Environment variable | Meaning |
|---|---|
| `BLENDER_MCP_BACKEND` | Default backend: `auto`, `live`, `headless`. |
| `BLENDER_MCP_FILE` | `.blend` file opened by the headless session when started lazily. |
| `BLENDER_MCP_LIVE_FILE` | Select the live Blender window whose open file matches this path when several answer. |
| `BLENDER_MCP_RUNTIME` | `auto` (Flatpak if installed, else native `blender` on PATH), `flatpak`, or `native`. |
| `BLENDER_MCP_ADDONS_DIR` | Override the detected add-ons directory. |
| `BLENDER_MCP_FLATPAK_APP` | Flatpak app id (default `org.blender.Blender`). |
| `BLENDER_MCP_BLENDER_CMD` | Highest-priority command prefix override (Flatpak, native, or custom). |
| `BLENDER_MCP_TIMEOUT` | Bridge request timeout in seconds (default 30; render/export may run longer). |
| `BLENDER_MCP_HTTP_TOKEN` | Bearer token for HTTP transport. |

## Packaging and user-facing files

- Python package with wheel/sdist; `uvx --from git+https://github.com/Lurima12/blender-mcp blender-mcp`
  and `pipx install git+https://github.com/Lurima12/blender-mcp` work from a clean install.
- `.mcpb` bundle in GitHub Releases built from `manifest.json` with `mcpb pack`.
- `README.md` order: what it does + example prompts, requirements, quick install,
  per-client setup, safety notes, troubleshooting, feedback (GitHub Issues link).
- `docs/TOOLS.md` and `docs/DEVELOPMENT.md` hold tool details and developer
  material moved out of the README. Issue templates live in `.github/ISSUE_TEMPLATE/`.

## Requirement trace

R1 not applicable (Godot repo); R2 typed Blender tools; R3 modes; R4 MCP
transports; R5 security; R6 packaging; R7 README/docs split; R8 GitHub hygiene;
R9 documentation updates and checkpoint commits/tags; R10 Flatpak or native
runtime auto-detection + dynamic add-on path (CR-1); R11 live render/export run
in a background worker without blocking the GUI/bridge (CR-1); R12 live undo
steps for typed edits/Python, backup snapshot tool, and per-session headless
file isolation (CR-2); R13 relative-remapped worker snapshots + synchronous
live fallback, broader live undo/redo tests, per-window live discovery with
`BLENDER_MCP_LIVE_FILE`, `read_only` Python flag, and worker timeout cleanup
(CR-3).
