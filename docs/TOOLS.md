# Tool reference

Every tool accepts `backend: "auto" | "live" | "headless"` (default `"auto"`).
**Live is preferred:** `auto` uses the running Blender add-on bridge whenever
it answers a ping, and only starts/uses the headless process when it does not.
If `BLENDER_MCP_BACKEND` is `live` or `headless`, `"auto"` follows that setting
as its default. Explicit `backend="live"` fails with `live_bridge_unavailable`
instead of falling back.

Success responses are JSON objects. Failures are MCP tool errors (`isError:
true`) whose text contains:

```json
{"ok": false, "error": {"code": "object_not_found", "message": "Object not found in active scene: Cube", "hint": "..."}}
```

**Live undo/redo:** each mutating call (`blender_create_scene`, object
add/update/delete, material create/assign, render settings, non-empty Python
execution unless `read_only=true`) calls `bpy.ops.ed.undo_push("MCP: ...")` in
live mode, so Blender's Ctrl+Z reverts the call as one step and redo reapplies
it. Headless/worker modes do not push undo steps. The live integration test
verifies undo/redo for object add, delete, update, material create, and material
assign using `read_only=true` helper snippets (so the helper itself adds no
undo step), then keeps using the bridge.

Object names are unique identifiers within the active scene (creating an object
with an existing name fails with `object_exists`). Colors are 0–1 RGB or RGBA
arrays. Output paths may be absolute or `~`-relative; relative render/export/save
paths resolve against the open `.blend` file's folder and fail with
`relative_path_requires_saved_file` when no file has been saved. Flatpak Blender
can only see paths under your home directory (`path_not_visible_to_flatpak`).

## Session and files

| Tool | Arguments | Returns / notes |
|---|---|---|
| `blender_get_state` | — | `backend`, `mode`, `blender_version`, `filepath`, `scene`, `object_count`, `dirty`, `managed_headless`, `live_available`, and `headless_start_seconds` when relevant. Starts a headless factory-startup session if no live bridge exists. |
| `blender_open_file` | `path` (`.blend`), `discard_unsaved=false` | Live: checks the add-on's dirty state, refuses with `unsaved_changes` unless allowed, then runs `wm.open_mainfile` (the bridge timer is persistent across file loads). Headless: checks dirty state, stops the old process and starts a new one on the file. Returns the new state with `opened: true`. Errors: `file_not_found`, `unsaved_changes`, `file_open_failed`. |
| `blender_save_file` | `path?` | Saves the current file, or saves to `path` (`.blend` appended when no suffix). Returns `filepath`, `dirty` (`false`), `size_bytes`. Errors: `save_path_required` when no path and the file is unsaved, `file_save_failed`. |
| `blender_backup_file` | `label?` | Snapshots the current in-memory session (including unsaved edits) to `<config>/backups/files/<stem>-<UTC timestamp>[-label].blend` via `file.snapshot` (`save_as_mainfile(copy=True)`); does not change the open file or its dirty state. Returns `path`, `size_bytes`, `source_file`, `scene`, `label`, `backend`. Errors: `backup_failed`, `snapshot_failed`. |

## Scenes

| Tool | Arguments | Returns / notes |
|---|---|---|
| `blender_list_scenes` | — | `scenes[]` with `name`, `object_count`, `is_active`; plus `active`. |
| `blender_create_scene` | `name` | Creates an empty scene and makes it the active window scene. Errors: `scene_exists`, `invalid_params`. |
| `blender_set_scene` | `name` | Switches the active window scene. Errors: `scene_not_found`. |

## Objects

| Tool | Arguments | Returns / notes |
|---|---|---|
| `blender_list_objects` | `object_type?` | Objects in the active scene filtered by type (`MESH`, `CAMERA`, `LIGHT`, `EMPTY`, …), with transforms, dimensions, materials, visibility, parent, data name. |
| `blender_get_object` | `name` | Adds modifiers and type-specific data: `mesh` (`vertices`, `edges`, `polygons`, `material_slots`), `camera` (`lens`, `sensor_width`, `camera_type`, clip range), or `light` (`light_type`, `energy`, `color`). |
| `blender_add_object` | `object_type="MESH"`, `name?`, `primitive?`, `location?`, `rotation_degrees?`, `scale?`, `material?`, `lens?`, `light_type?`, `energy?`, `light_color?` | Adds an object to the active scene and returns its detail. See below for types and primitives. |
| `blender_update_object` | `name`, `location?`, `rotation_degrees?`, `scale?`, `dimensions?`, `hide_render?`, `hide_viewport?`, `lens?`, `energy?`, `light_color?` | Validates every provided field before changing anything. `lens` needs a CAMERA (`not_a_camera`); `energy`/`light_color` need a LIGHT (`not_a_light`). |
| `blender_delete_object` | `name` | Unlinks/removes the object and deletes its data block if no longer used (`data_removed`). |

### `blender_add_object` details

| `object_type` | Behaviour |
|---|---|
| `MESH` | Uses a primitive (default `cube`): `cube` (2 m), `sphere`/`uv_sphere` (r=1), `ico_sphere` (r=1), `cylinder` (r=1, depth 2), `cone` (r1=1, r2=0, depth 2), `plane` (2 m), `grid` (10×10, 2 m), `circle` (r=1, unfilled), `torus` (major 1, minor 0.25), `monkey` (2 m). `location`/`rotation_degrees` are passed to the primitive operator; `scale` is applied to the object. An optional `material` must already exist. |
| `CAMERA` | Data-API camera with default lens 50 mm (`lens` must be 1–500). |
| `LIGHT` | `light_type`: `POINT` (default), `SUN`, `SPOT`, `AREA`. Default energy: 1000 W for point/spot/area, 3 for sun; `energy` must be ≥ 0. `light_color` is RGB/RGBA 0–1. |
| `EMPTY` | Empty object with display size 0.5. |

## Materials

| Tool | Arguments | Returns / notes |
|---|---|---|
| `blender_list_materials` | — | Materials with `name`, `base_color` RGBA, `metallic`, `roughness`, `alpha`, `emission_color`, `emission_strength`, `users`. |
| `blender_create_material` | `name`, `base_color=[0.8,0.8,0.8,1.0]`, `metallic=0.0`, `roughness=0.5`, `emission_color?`, `emission_strength=0.0`, `alpha=1.0` | Creates a Principled BSDF material. `base_color`/`metallic`/`roughness`/`alpha` must be 0–1; `emission_color` components ≥ 0; `emission_strength` ≥ 0. Errors: `material_exists`, `invalid_params`. |
| `blender_assign_material` | `object_name`, `material_name` | Puts the material in slot 0 of a MESH (creating the slot if needed). Errors: `object_not_found`, `material_not_found`, `not_a_mesh`. |

## Render, export, Python

| Tool | Arguments | Returns / notes |
|---|---|---|
| `blender_render_image` | `output_path`, `camera?`, `engine?`, `resolution_x?`, `resolution_y?`, `samples?`, `timeout_seconds=180`, `execution="worker"\|"main_thread"` | Renders the active scene to PNG (`.png` appended when no suffix). `engine`: `BLENDER_EEVEE`, `CYCLES`, or `BLENDER_WORKBENCH` (short aliases `EEVEE`, `WORKBENCH` accepted). Passing width/height resets resolution percentage to 100. `samples` sets Cycles samples or EEVEE TAA samples; ignored with a note for Workbench. Settings persist. **Live mode (`execution="worker"`, default):** main thread applies settings and writes a temporary snapshot `.blend` (`file.snapshot`, `save_as_mainfile(copy=True, relative_remap=True)` so relative assets keep resolving even when a read-only source folder forces the snapshot into the config dir); rendering runs in a separate headless Blender worker started with `--factory-startup` so UI/bridge stay responsive. Result includes `background_worker: true`, `execution: "background_worker"`, `snapshot_used: true`; snapshot/job/result files are removed on success, timeout, or crash. `execution="main_thread"` renders synchronously in the live GUI (blocks UI, no worker snapshot) and reports `execution: "main_thread"`. Headless always renders synchronously. Returns actual PNG `width`/`height`, `output_path`, `engine`, `samples`, `camera`, `elapsed_seconds`, `file_size_bytes`, `backend`. Host verifies PNG signature/dimensions and removes stale output first. Errors: `no_camera`, `invalid_engine`, `invalid_params`, `render_failed`, `render_timed_out`. |
| `blender_export_scene` | `filepath`, `format="glb"`, `selected_only=false`, `apply_modifiers=true`, `timeout_seconds=120`, `execution="worker"\|"main_thread"` | Exports the active scene. Formats/extensions: `glb/.glb`, `gltf/.gltf` (separate + `.bin`), `fbx/.fbx`, `obj/.obj`, `stl/.stl`; extension appended when missing, mismatched extension → `invalid_path`. Uses Blender 5.3 operators `export_scene.gltf`, `export_scene.fbx`, `wm.obj_export`, `wm.stl_export`. **Live (`execution="worker"`, default):** snapshots the scene to a temp `.blend` (same relative-path remap) and exports in a background `--factory-startup` worker; selected object names are copied and re-selected in the worker for `selected_only=true`; result includes `background_worker: true`, `execution: "background_worker"`, `snapshot_used: true`. `execution="main_thread"` exports synchronously in the live GUI (`execution: "main_thread"`). Headless exports synchronously regardless. Returns `filepath`, `format`, `selected_only`, `apply_modifiers`, `file_size_bytes`, `backend`. Errors: `invalid_format`, `export_failed`, `export_timed_out`. |
| `blender_execute_python` | `code`, `timeout_seconds=30`, `read_only=false` | Evaluates as an expression if possible, otherwise `exec`s statements. Namespace: `bpy`, `bmesh`, `mathutils`, `Vector`, `Matrix`, `C` (context), `D` (data), `scene` (active scene), `result`. Returns `result` (JSON-converted: Vector/Euler/Matrix become lists, ID objects become `{id_type, name}`), captured `stdout`, `stderr`, `mode`, `read_only`, `backend`. Expression value is returned; for statements assign `result = ...`. Exceptions return `python_runtime_error` with traceback text; socket timeouts return `python_timed_out`. Non-empty code marks the session dirty and pushes a live undo step unless `read_only=true` (use only for code that does not modify Blender data; verified to keep a clean session clean). |

## Render performance notes

Tested under Flatpak Blender 5.3.0 with the default sample counts on a small
160×120 scene: Cycles (4 samples) finished under 2 s, Workbench about 1 s, and
the first EEVEE render took about 19 s while shaders compiled. Use Cycles or
Workbench for quick previews and EEVEE when its shader cache is warm.

## Error codes

| Code | Meaning |
|---|---|
| `invalid_backend`, `invalid_params`, `invalid_config`, `invalid_path`, `invalid_format` | Caller/configuration mistakes. |
| `file_not_found`, `unsaved_changes`, `file_open_failed`, `file_save_failed`, `save_path_required` | File open/save problems. |
| `relative_path_requires_saved_file`, `path_not_visible_to_flatpak` | Output path rules for unsaved files / Flatpak-visible paths (native mode is unrestricted). |
| `snapshot_failed`, `backup_failed` | The snapshot for the background worker/backup could not be written. |
| `multiple_live_sessions` | More than one live Blender answers and `BLENDER_MCP_LIVE_FILE`/`--live-file` did not select one; `details.files`/`ports` list candidates. |
| `live_bridge_unavailable`, `headless_start_failed`, `headless_not_running`, `app_launch_failed`, `app_not_found` | Bridge/app launch problems; check `details.output` or `~/.config/blender-mcp/headless.log`. |
| `bridge_timeout`, `bridge_unreachable`, `bridge_protocol_error` | Transport problems between MCP server and Blender. |
| `scene_exists`, `scene_not_found`, `scene_switch_failed` | Scene operations. |
| `object_not_found`, `object_exists`, `invalid_object_type`, `invalid_primitive`, `object_add_failed`, `not_a_camera`, `not_a_light`, `not_a_mesh` | Object operations. |
| `material_not_found`, `material_exists` | Material operations. |
| `no_camera`, `invalid_engine`, `render_failed`, `render_timed_out` | Render problems. |
| `export_failed`, `export_timed_out` | Export problems. |
| `python_runtime_error`, `python_timed_out` | Python fallback problems. |
