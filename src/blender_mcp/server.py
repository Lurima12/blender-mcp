"""MCPServer assembly and typed blender_* tools."""

from __future__ import annotations

import atexit
import json
import sys
import traceback
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import __version__, operations
from .backends import BackendManager
from .config import Config
from .errors import BlenderMcpError

BackendMode = Literal["auto", "live", "headless"]

INSTRUCTIONS = (
    "Controls Blender 5.3 through a headless background process or a live GUI add-on bridge. "
    "Call blender_get_state first to see the resolved backend, open .blend file, active scene, and dirty flag. "
    "Every tool accepts backend='auto' (live Blender when its add-on bridge answers, otherwise headless). "
    "Object names are unique identifiers; missing names return object_not_found. Relative render/export paths "
    "resolve against the open .blend directory and require a saved file. Use blender_execute_python for anything "
    "the typed tools do not cover. Opening another file refuses to discard unsaved changes unless discard_unsaved=true."
)


def _call(func, *args, **kwargs):
    try:
        return func(*args, **kwargs)
    except BlenderMcpError as exc:
        payload = {"ok": False, "error": exc.to_dict()}
        raise ToolError(json.dumps(payload, ensure_ascii=False)) from None
    except Exception as exc:  # keep MCP errors structured while logging details locally
        traceback.print_exc(file=sys.stderr)
        payload = {"ok": False, "error": {"code": "internal_error", "message": f"{type(exc).__name__}: {exc}"}}
        raise ToolError(json.dumps(payload, ensure_ascii=False)) from None


def create_server(config: Config | None = None, manager: BackendManager | None = None) -> MCPServer:
    cfg = config or Config.from_env()
    mgr = manager or BackendManager(cfg)
    atexit.register(mgr.close)
    server = MCPServer("blender-mcp", version=__version__, instructions=INSTRUCTIONS)

    # --- session and files -------------------------------------------------------------
    @server.tool()
    def blender_backup_file(label: str | None = None, backend: BackendMode = "auto") -> dict[str, Any]:
        """Snapshot the current Blender session (including unsaved edits) into a .blend backup.

        Backups are stored under the server config `backups/files` folder and can be opened later.
        """
        return _call(operations.backup_file, mgr, label, backend)

    @server.tool()
    def blender_get_state(backend: BackendMode = "auto") -> dict[str, Any]:
        """Show resolved backend, Blender version, open file path, active scene, object count, dirty flag, and live/headless status."""
        return _call(operations.get_state, mgr, backend)

    @server.tool()
    def blender_open_file(path: str, discard_unsaved: bool = False, backend: BackendMode = "auto") -> dict[str, Any]:
        """Open a .blend file.

        Live uses the open Blender; headless (re)starts the managed process. Unsaved changes are refused
        unless discard_unsaved=true.
        """
        return _call(operations.open_file, mgr, path, discard_unsaved, backend)

    @server.tool()
    def blender_save_file(path: str | None = None, backend: BackendMode = "auto") -> dict[str, Any]:
        """Save the current .blend file, or save as/at `path` (absolute or relative to the current file).

        Appends .blend when no extension is given.
        """
        return _call(operations.save_file, mgr, path, backend)

    # --- scenes ------------------------------------------------------------------------
    @server.tool()
    def blender_list_scenes(backend: BackendMode = "auto") -> dict[str, Any]:
        """List scenes in the open Blender session with object counts and which scene is active."""
        return _call(operations.list_scenes, mgr, backend)

    @server.tool()
    def blender_create_scene(name: str, backend: BackendMode = "auto") -> dict[str, Any]:
        """Create a new empty scene and make it the active scene."""
        return _call(operations.create_scene, mgr, name, backend)

    @server.tool()
    def blender_set_scene(name: str, backend: BackendMode = "auto") -> dict[str, Any]:
        """Make an existing scene the active scene."""
        return _call(operations.set_scene, mgr, name, backend)

    # --- objects -----------------------------------------------------------------------
    @server.tool()
    def blender_list_objects(object_type: str | None = None, backend: BackendMode = "auto") -> dict[str, Any]:
        """List objects in the active scene (optionally filter by type, e.g. MESH, CAMERA, LIGHT, EMPTY)."""
        return _call(operations.list_objects, mgr, object_type, backend)

    @server.tool()
    def blender_get_object(name: str, backend: BackendMode = "auto") -> dict[str, Any]:
        """Get one object's transforms, dimensions, materials, modifiers, and mesh/camera/light details."""
        return _call(operations.get_object, mgr, name, backend)

    @server.tool()
    def blender_add_object(
        object_type: str = "MESH",
        name: str | None = None,
        primitive: str | None = None,
        location: list[float] | None = None,
        rotation_degrees: list[float] | None = None,
        scale: list[float] | None = None,
        material: str | None = None,
        lens: float | None = None,
        light_type: str | None = None,
        energy: float | None = None,
        light_color: list[float] | None = None,
        backend: BackendMode = "auto",
    ) -> dict[str, Any]:
        """Add an object to the active scene.

        MESH primitives: cube (default), sphere, uv_sphere, ico_sphere, cylinder, cone, plane, grid, circle,
        torus, monkey. Other types: CAMERA, LIGHT (POINT/SUN/SPOT/AREA), EMPTY.
        """
        params: dict[str, Any] = {"object_type": object_type}
        optional = {
            "name": name,
            "primitive": primitive,
            "location": location,
            "rotation_degrees": rotation_degrees,
            "scale": scale,
            "material": material,
            "lens": lens,
            "light_type": light_type,
            "energy": energy,
            "light_color": light_color,
        }
        params.update({key: value for key, value in optional.items() if value is not None})
        return _call(operations.add_object, mgr, params, backend)

    @server.tool()
    def blender_update_object(
        name: str,
        location: list[float] | None = None,
        rotation_degrees: list[float] | None = None,
        scale: list[float] | None = None,
        dimensions: list[float] | None = None,
        hide_render: bool | None = None,
        hide_viewport: bool | None = None,
        lens: float | None = None,
        energy: float | None = None,
        light_color: list[float] | None = None,
        backend: BackendMode = "auto",
    ) -> dict[str, Any]:
        """Update only the provided fields on an object. lens applies to CAMERA; energy/light_color apply to LIGHT."""
        params: dict[str, Any] = {"name": name}
        optional = {
            "location": location,
            "rotation_degrees": rotation_degrees,
            "scale": scale,
            "dimensions": dimensions,
            "hide_render": hide_render,
            "hide_viewport": hide_viewport,
            "lens": lens,
            "energy": energy,
            "light_color": light_color,
        }
        params.update({key: value for key, value in optional.items() if value is not None})
        return _call(operations.update_object, mgr, params, backend)

    @server.tool()
    def blender_delete_object(name: str, backend: BackendMode = "auto") -> dict[str, Any]:
        """Remove an object from the active scene and delete its data block when no longer used."""
        return _call(operations.delete_object, mgr, name, backend)

    # --- materials ---------------------------------------------------------------------
    @server.tool()
    def blender_list_materials(backend: BackendMode = "auto") -> dict[str, Any]:
        """List materials with base color, metallic, roughness, alpha, and emission values."""
        return _call(operations.list_materials, mgr, backend)

    @server.tool()
    def blender_create_material(
        name: str,
        base_color: list[float] = [0.8, 0.8, 0.8, 1.0],  # noqa: B006 - read-only default copied into JSON
        metallic: float = 0.0,
        roughness: float = 0.5,
        emission_color: list[float] | None = None,
        emission_strength: float = 0.0,
        alpha: float = 1.0,
        backend: BackendMode = "auto",
    ) -> dict[str, Any]:
        """Create a Principled material. Colors are 0-1 RGB/RGBA arrays; metallic/roughness/alpha are 0-1."""
        params: dict[str, Any] = {
            "name": name,
            "base_color": base_color,
            "metallic": metallic,
            "roughness": roughness,
            "emission_strength": emission_strength,
            "alpha": alpha,
        }
        if emission_color is not None:
            params["emission_color"] = emission_color
        return _call(operations.create_material, mgr, params, backend)

    @server.tool()
    def blender_assign_material(object_name: str, material_name: str, backend: BackendMode = "auto") -> dict[str, Any]:
        """Assign a material to the first material slot of a MESH object (creating a slot if needed)."""
        return _call(operations.assign_material, mgr, object_name, material_name, backend)

    # --- render, export, fallback ------------------------------------------------------
    @server.tool()
    def blender_render_image(
        output_path: str,
        camera: str | None = None,
        engine: str | None = None,
        resolution_x: int | None = None,
        resolution_y: int | None = None,
        samples: int | None = None,
        timeout_seconds: float = 180,
        execution: Literal["worker", "main_thread"] = "worker",
        backend: BackendMode = "auto",
    ) -> dict[str, Any]:
        """Render the active scene to a PNG. engine: BLENDER_EEVEE, CYCLES, or BLENDER_WORKBENCH; supplied settings persist on the scene."""
        return _call(
            operations.render_image,
            mgr,
            output_path=output_path,
            camera=camera,
            engine=engine,
            resolution_x=resolution_x,
            resolution_y=resolution_y,
            samples=samples,
            timeout_seconds=timeout_seconds,
            backend=backend,
            execution=execution,
        )

    @server.tool()
    def blender_export_scene(
        filepath: str,
        format: str = "glb",  # noqa: A002 - user-facing MCP parameter name
        selected_only: bool = False,
        apply_modifiers: bool = True,
        timeout_seconds: float = 120,
        execution: Literal["worker", "main_thread"] = "worker",
        backend: BackendMode = "auto",
    ) -> dict[str, Any]:
        """Export the active scene as glb, gltf, fbx, obj, or stl. The matching extension is appended when missing."""
        return _call(
            operations.export_scene,
            mgr,
            filepath=filepath,
            fmt=format,
            selected_only=selected_only,
            apply_modifiers=apply_modifiers,
            timeout_seconds=timeout_seconds,
            backend=backend,
            execution=execution,
        )

    @server.tool()
    def blender_execute_python(
        code: str,
        timeout_seconds: float = 30,
        read_only: bool = False,
        backend: BackendMode = "auto",
    ) -> dict[str, Any]:
        """Execute Python in Blender and return {result, stdout, stderr, read_only}.

        `bpy`, `bmesh`, `mathutils`, `Vector`, `Matrix`, `C` (context), `D` (data), and `scene` are in scope.
        An expression value or `result` variable is returned. Non-empty code marks the session dirty and
        pushes an undo step in live mode unless read_only=true; pass read_only=true only for code that
        does not modify Blender data.
        """
        return _call(operations.execute_python, mgr, code, timeout_seconds, backend, read_only)

    return server
