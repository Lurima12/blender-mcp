"""Typed Blender bridge actions. Every function here runs on Blender's main thread."""

from __future__ import annotations

import contextlib
import io
import math
import os
import time
import traceback

import bmesh
import bpy
import mathutils
from mathutils import Matrix, Vector

SUPPORTED_EXPORT_FORMATS = ("glb", "gltf", "fbx", "obj", "stl")
SUPPORTED_ENGINES = {
    "BLENDER_EEVEE": "BLENDER_EEVEE",
    "EEVEE": "BLENDER_EEVEE",
    "BLENDER_WORKBENCH": "BLENDER_WORKBENCH",
    "WORKBENCH": "BLENDER_WORKBENCH",
    "CYCLES": "CYCLES",
}
MESH_PRIMITIVES = {
    "cube": ("primitive_cube_add", {"size": 2.0}),
    "sphere": ("primitive_uv_sphere_add", {"radius": 1.0, "segments": 32, "ring_count": 16}),
    "uv_sphere": ("primitive_uv_sphere_add", {"radius": 1.0, "segments": 32, "ring_count": 16}),
    "ico_sphere": ("primitive_ico_sphere_add", {"radius": 1.0, "subdivisions": 2}),
    "cylinder": ("primitive_cylinder_add", {"radius": 1.0, "depth": 2.0, "vertices": 32}),
    "cone": ("primitive_cone_add", {"radius1": 1.0, "radius2": 0.0, "depth": 2.0, "vertices": 32}),
    "plane": ("primitive_plane_add", {"size": 2.0}),
    "grid": ("primitive_grid_add", {"x_subdivisions": 10, "y_subdivisions": 10, "size": 2.0}),
    "circle": ("primitive_circle_add", {"radius": 1.0, "vertices": 32, "fill_type": "NOTHING"}),
    "torus": ("primitive_torus_add", {"major_radius": 1.0, "minor_radius": 0.25, "major_segments": 48, "minor_segments": 12}),
    "monkey": ("primitive_monkey_add", {"size": 2.0}),
}
LIGHT_TYPES = ("POINT", "SUN", "SPOT", "AREA")


class ActionError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _ok(result: dict) -> dict:
    return {"ok": True, "result": result}


def _fail(code: str, message: str) -> dict:
    return {"ok": False, "error": {"code": code, "message": message}}


def _scene():
    return bpy.context.scene


def _set_active_scene(scene) -> None:
    window = bpy.context.window
    if window is None and bpy.data.window_managers and bpy.data.window_managers[0].windows:
        window = bpy.data.window_managers[0].windows[0]
    if window is None:
        raise ActionError("scene_switch_failed", "Blender has no window context to activate a scene")
    window.scene = scene


def _round_list(values, digits: int = 5) -> list:
    return [round(float(v), digits) for v in values]


def _vec3(raw, name: str) -> tuple[float, float, float]:
    if not isinstance(raw, (list, tuple)) or len(raw) != 3:
        raise ActionError("invalid_params", f"{name} must be an array of 3 numbers")
    out = []
    for item in raw:
        if isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(float(item)):
            raise ActionError("invalid_params", f"{name} must contain only finite numbers")
        out.append(float(item))
    return out[0], out[1], out[2]


def _rgba(raw, name: str, *, allow_alpha: bool = True) -> tuple[float, float, float, float]:
    if not isinstance(raw, (list, tuple)) or len(raw) not in (3, 4):
        raise ActionError("invalid_params", f"{name} must be an array of 3 or 4 numbers")
    values = []
    for item in raw:
        if isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(float(item)):
            raise ActionError("invalid_params", f"{name} must contain only finite numbers")
        values.append(float(item))
    if len(values) == 3:
        values.append(1.0)
    return values[0], values[1], values[2], values[3] if allow_alpha else 1.0


def _unit(value, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ActionError("invalid_params", f"{name} must be a finite number")
    number = float(value)
    if not 0.0 <= number <= 1.0:
        raise ActionError("invalid_params", f"{name} must be between 0.0 and 1.0")
    return number


def _resolve_input_path(raw: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ActionError("invalid_path", "path must not be empty")
    value = os.path.expanduser(raw.strip())
    if not os.path.isabs(value):
        if not bpy.data.filepath:
            raise ActionError("relative_path_requires_saved_file", "Relative paths need a saved .blend file")
        value = os.path.join(os.path.dirname(bpy.data.filepath), value)
    return os.path.abspath(value)


def _resolve_output_path(raw: str, *, suffix: str, label: str, allow_other_suffix: bool = False) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ActionError("invalid_path", f"{label} must not be empty")
    value = os.path.expanduser(raw.strip())
    if not os.path.isabs(value):
        if not bpy.data.filepath:
            raise ActionError("relative_path_requires_saved_file", "Relative paths need a saved .blend file")
        value = os.path.join(os.path.dirname(bpy.data.filepath), value)
    path = os.path.abspath(value)
    if suffix:
        root, ext = os.path.splitext(path)
        if ext == "":
            path = root + suffix
        elif not allow_other_suffix and ext.lower() != suffix.lower():
            raise ActionError("invalid_path", f"{label} must end with {suffix}")
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    return path


def _get_object(name: str):
    obj = _scene().objects.get(name)
    if obj is None:
        raise ActionError("object_not_found", f"Object not found in active scene: {name}")
    return obj


def _object_summary(obj) -> dict:
    try:
        bpy.context.view_layer.update()
    except Exception:
        pass
    materials = []
    data = obj.data
    if data is not None and hasattr(data, "materials"):
        materials = [mat.name for mat in data.materials if mat is not None]
    return {
        "name": obj.name,
        "type": obj.type,
        "location": _round_list(obj.location),
        "rotation_degrees": [round(math.degrees(v), 4) for v in obj.rotation_euler],
        "scale": _round_list(obj.scale),
        "dimensions": _round_list(obj.dimensions),
        "materials": materials,
        "hide_render": bool(obj.hide_render),
        "hide_viewport": bool(obj.hide_viewport),
        "parent": obj.parent.name if obj.parent else None,
        "data": data.name if data is not None else None,
    }


def _principled_node(material):
    if not material.use_nodes or material.node_tree is None:
        material.use_nodes = True
    for node in material.node_tree.nodes:
        if node.type == "BSDF_PRINCIPLED":
            return node
    node = material.node_tree.nodes.new("ShaderNodeBsdfPrincipled")
    output = next((n for n in material.node_tree.nodes if n.type == "OUTPUT_MATERIAL"), None)
    if output is None:
        output = material.node_tree.nodes.new("ShaderNodeOutputMaterial")
    material.node_tree.links.new(node.outputs["BSDF"], output.inputs["Surface"])
    return node


def _set_input(node, name: str, value) -> None:
    socket = node.inputs.get(name)
    if socket is not None:
        socket.default_value = value


def _input_value(node, name: str, default):
    socket = node.inputs.get(name)
    if socket is None:
        return default
    value = socket.default_value
    if hasattr(value, "__len__") and not isinstance(value, str):
        return list(value)
    return value


def _material_summary(material) -> dict:
    try:
        node = _principled_node(material)
        base = _input_value(node, "Base Color", list(material.diffuse_color))
        alpha = float(_input_value(node, "Alpha", 1.0))
        base = [float(base[0]), float(base[1]), float(base[2]), alpha]
        return {
            "name": material.name,
            "base_color": [round(float(v), 5) for v in base[:4]],
            "metallic": round(float(_input_value(node, "Metallic", 0.0)), 5),
            "roughness": round(float(_input_value(node, "Roughness", 0.5)), 5),
            "alpha": round(alpha, 5),
            "emission_color": [round(float(v), 5) for v in list(_input_value(node, "Emission Color", [0.0, 0.0, 0.0, 1.0]))[:3]],
            "emission_strength": round(float(_input_value(node, "Emission Strength", 0.0)), 5),
            "users": int(material.users),
        }
    except Exception as exc:
        return {"name": material.name, "error": f"{type(exc).__name__}: {exc}"}


def _jsonable(value, depth: int = 0):
    if depth > 8:
        return str(value)
    if value is None or isinstance(value, (bool, int, float, str)):
        if isinstance(value, float) and not math.isfinite(value):
            return str(value)
        return value
    if isinstance(value, dict):
        return {str(k): _jsonable(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v, depth + 1) for v in value]
    if isinstance(value, (Vector, mathutils.Euler, mathutils.Quaternion, mathutils.Color)):
        return [_jsonable(v, depth + 1) for v in value]
    if isinstance(value, Matrix):
        return [[_jsonable(v, depth + 1) for v in row] for row in value]
    if isinstance(value, bpy.types.ID):
        return {"id_type": type(value).__name__, "name": value.name}
    return str(value)


class BlenderActions:
    def __init__(self, mode: str = "headless") -> None:
        self.mode = mode
        # Blender's bpy.data.is_dirty is unreliable for data-API edits and always false in
        # some background contexts, so the bridge also tracks its own unsaved changes.
        self._dirty = False

    def _is_dirty(self) -> bool:
        if self._dirty:
            return True
        try:
            return bool(bpy.data.is_dirty)
        except Exception:
            return False

    def _mark_dirty(self) -> None:
        self._dirty = True

    def _push_undo(self, label: str) -> None:
        """Record one undo step in the live GUI so bridge edits can be reverted with Ctrl+Z."""
        if self.mode != "live":
            return
        try:
            bpy.ops.ed.undo_push(message=f"MCP: {label}")
        except Exception:
            pass

    def dispatch(self, action: str, params: dict) -> dict:
        handlers = {
            "ping": self._ping,
            "state": self._state,
            "file.open": self._file_open,
            "file.save": self._file_save,
            "file.snapshot": self._file_snapshot,
            "scene.list": self._scene_list,
            "scene.create": self._scene_create,
            "scene.set": self._scene_set,
            "object.list": self._object_list,
            "object.get": self._object_get,
            "object.add": self._object_add,
            "object.update": self._object_update,
            "object.delete": self._object_delete,
            "material.list": self._material_list,
            "material.create": self._material_create,
            "material.assign": self._material_assign,
            "render.image": self._render_image,
            "export.scene": self._export_scene,
            "python.execute": self._python_execute,
        }
        handler = handlers.get(action)
        if handler is None:
            return _fail("unknown_action", f"Unknown action: {action}")
        try:
            return _ok(handler(params))
        except ActionError as exc:
            return _fail(exc.code, exc.message)
        except Exception as exc:
            return _fail("internal_error", f"{type(exc).__name__}: {exc}")

    # --- basic ---------------------------------------------------------------
    def _ping(self, _params: dict) -> dict:
        return {"service": "blender-mcp", "mode": self.mode, "version": bpy.app.version_string, "pid": os.getpid()}

    def _state(self, _params: dict) -> dict:
        scene = _scene()
        return {
            "service": "blender-mcp",
            "mode": self.mode,
            "blender_version": bpy.app.version_string,
            "filepath": bpy.data.filepath or "",
            "scene": scene.name,
            "object_count": len(scene.objects),
            "dirty": self._is_dirty(),
            "pid": os.getpid(),
        }

    # --- files ---------------------------------------------------------------
    def _file_open(self, params: dict) -> dict:
        path = _resolve_input_path(str(params.get("path", "")))
        if not os.path.isfile(path):
            raise ActionError("file_not_found", f".blend file not found: {path}")
        discard = bool(params.get("discard_unsaved", False))
        if self._is_dirty() and not discard:
            raise ActionError(
                "unsaved_changes",
                "The current Blender file has unsaved changes. Save it or pass discard_unsaved=true.",
            )
        try:
            result = bpy.ops.wm.open_mainfile(filepath=path)
        except RuntimeError as exc:
            raise ActionError("file_open_failed", f"Blender could not open {path}: {exc}") from exc
        if "FINISHED" not in result:
            raise ActionError("file_open_failed", f"Blender did not finish opening {path}: {sorted(result)}")
        self._dirty = False
        return self._state({})

    def _file_snapshot(self, params: dict) -> dict:
        path = _resolve_output_path(str(params.get("path", "")), suffix=".blend", label="path")
        scene = _scene()
        render_settings = params.get("render_settings")
        if render_settings is not None:
            if not isinstance(render_settings, dict):
                raise ActionError("invalid_params", "render_settings must be an object")
            if render_settings:
                self._apply_render_settings(scene, render_settings)
                self._mark_dirty()
                self._push_undo("render settings")
        was_dirty = self._is_dirty()
        try:
            # relative_remap keeps relative asset paths pointing at their original files when the
            # snapshot is written to another directory (for example a read-only source folder).
            result = bpy.ops.wm.save_as_mainfile(filepath=path, copy=True, relative_remap=True)
        except RuntimeError as exc:
            raise ActionError("snapshot_failed", f"Blender could not create a snapshot: {exc}") from exc
        if "FINISHED" not in result or not os.path.isfile(path):
            raise ActionError("snapshot_failed", f"Blender did not create the snapshot {path}")
        if was_dirty:
            # copy=True must not make the live session look clean.
            self._dirty = True
        selected = [obj.name for obj in scene.objects if obj.select_get()]
        return {"snapshot_path": path, "size_bytes": os.path.getsize(path), "selected_objects": selected}

    def _file_save(self, params: dict) -> dict:
        raw_path = params.get("path")
        try:
            if raw_path:
                path = _resolve_output_path(str(raw_path), suffix=".blend", label="path")
                result = bpy.ops.wm.save_as_mainfile(filepath=path)
            elif bpy.data.filepath:
                path = bpy.data.filepath
                result = bpy.ops.wm.save_mainfile()
            else:
                raise ActionError("save_path_required", "This .blend file has never been saved; pass path.")
        except ActionError:
            raise
        except RuntimeError as exc:
            raise ActionError("file_save_failed", f"Blender could not save the file: {exc}") from exc
        if "FINISHED" not in result:
            raise ActionError("file_save_failed", f"Blender did not finish saving: {sorted(result)}")
        self._dirty = False
        return {
            "filepath": bpy.data.filepath or path,
            # bpy.data.is_dirty can update a tick after save_as_mainfile inside a timer callback;
            # a completed save is clean by definition.
            "dirty": False,
            "size_bytes": os.path.getsize(path) if os.path.isfile(path) else None,
        }

    # --- scenes --------------------------------------------------------------
    def _scene_list(self, _params: dict) -> dict:
        active = _scene().name
        return {
            "scenes": [{"name": s.name, "object_count": len(s.objects), "is_active": s.name == active} for s in bpy.data.scenes],
            "active": active,
        }

    def _scene_create(self, params: dict) -> dict:
        name = str(params.get("name", "")).strip()
        if not name:
            raise ActionError("invalid_params", "name must not be empty")
        if bpy.data.scenes.get(name) is not None:
            raise ActionError("scene_exists", f"A scene named {name!r} already exists")
        scene = bpy.data.scenes.new(name)
        _set_active_scene(scene)
        self._mark_dirty()
        self._push_undo("create scene")
        return {"name": scene.name, "active": _scene().name, "object_count": len(scene.objects)}

    def _scene_set(self, params: dict) -> dict:
        name = str(params.get("name", "")).strip()
        scene = bpy.data.scenes.get(name)
        if scene is None:
            raise ActionError("scene_not_found", f"Scene not found: {name}")
        _set_active_scene(scene)
        return {"name": scene.name, "active": _scene().name, "object_count": len(scene.objects)}

    # --- objects -------------------------------------------------------------
    def _object_list(self, params: dict) -> dict:
        wanted = params.get("object_type")
        filter_type = str(wanted).strip().upper() if wanted else None
        scene = _scene()
        objects = []
        for obj in scene.objects:
            if filter_type and obj.type != filter_type:
                continue
            objects.append(_object_summary(obj))
        return {"scene": scene.name, "objects": objects, "count": len(objects)}

    def _object_get(self, params: dict) -> dict:
        obj = _get_object(str(params.get("name", "")))
        detail = _object_summary(obj)
        detail["modifiers"] = [{"name": mod.name, "type": mod.type} for mod in obj.modifiers]
        data = obj.data
        if obj.type == "MESH" and data is not None:
            detail["mesh"] = {
                "vertices": len(data.vertices),
                "edges": len(data.edges),
                "polygons": len(data.polygons),
                "material_slots": len(data.materials),
            }
        elif obj.type == "CAMERA" and data is not None:
            detail["camera"] = {
                "lens": round(float(data.lens), 4),
                "sensor_width": round(float(data.sensor_width), 4),
                "camera_type": data.type,
                "clip_start": round(float(data.clip_start), 5),
                "clip_end": round(float(data.clip_end), 3),
            }
        elif obj.type == "LIGHT" and data is not None:
            detail["light"] = {
                "light_type": data.type,
                "energy": round(float(data.energy), 4),
                "color": _round_list(data.color),
            }
        return detail

    def _object_add(self, params: dict) -> dict:
        object_type = str(params.get("object_type", "MESH")).strip().upper()
        if object_type not in ("MESH", "CAMERA", "LIGHT", "EMPTY"):
            raise ActionError("invalid_object_type", "object_type must be one of: MESH, CAMERA, LIGHT, EMPTY")
        name = params.get("name")
        if name is not None:
            name = str(name).strip()
            if not name:
                raise ActionError("invalid_params", "name must not be empty when provided")
            if bpy.data.objects.get(name) is not None:
                raise ActionError("object_exists", f"An object named {name!r} already exists")
        location = _vec3(params.get("location", [0.0, 0.0, 0.0]), "location")
        rotation_degrees = _vec3(params.get("rotation_degrees", [0.0, 0.0, 0.0]), "rotation_degrees")
        scale = _vec3(params.get("scale", [1.0, 1.0, 1.0]), "scale")
        rotation = tuple(math.radians(v) for v in rotation_degrees)

        material_name = params.get("material")
        material = None
        if material_name is not None:
            material = bpy.data.materials.get(str(material_name))
            if material is None:
                raise ActionError("material_not_found", f"Material not found: {material_name}")
            if object_type != "MESH":
                raise ActionError("invalid_params", "material can only be assigned to MESH objects")

        scene = _scene()
        if object_type == "MESH":
            primitive = str(params.get("primitive") or "cube").strip().lower()
            if primitive not in MESH_PRIMITIVES:
                raise ActionError("invalid_primitive", f"primitive must be one of: {', '.join(sorted(MESH_PRIMITIVES))}")
            op_name, kwargs = MESH_PRIMITIVES[primitive]
            active = bpy.context.view_layer.objects.active if bpy.context.view_layer else None
            if active is not None and active.mode != "OBJECT":
                try:
                    bpy.ops.object.mode_set(mode="OBJECT")
                except RuntimeError:
                    pass
            before = set(scene.objects)
            try:
                operator = getattr(bpy.ops.mesh, op_name)
                operator(location=location, rotation=rotation, **kwargs)
            except RuntimeError as exc:
                raise ActionError("object_add_failed", f"Blender could not add a {primitive}: {exc}") from exc
            created = [obj for obj in scene.objects if obj not in before]
            obj = created[0] if created else None
            if obj is None:
                raise ActionError("object_add_failed", f"Blender did not create a {primitive} object")
            obj.rotation_mode = "XYZ"
            obj.location = location
            obj.rotation_euler = rotation
            obj.scale = scale
        elif object_type == "CAMERA":
            data = bpy.data.cameras.new(name or "Camera")
            obj = bpy.data.objects.new(name or data.name, data)
            scene.collection.objects.link(obj)
            obj.location = location
            obj.rotation_mode = "XYZ"
            obj.rotation_euler = rotation
            obj.scale = scale
            if params.get("lens") is not None:
                lens = params["lens"]
                if isinstance(lens, bool) or not isinstance(lens, (int, float)) or not (1.0 <= float(lens) <= 500.0):
                    raise ActionError("invalid_params", "lens must be between 1 and 500 mm")
                data.lens = float(lens)
        elif object_type == "LIGHT":
            light_type = str(params.get("light_type") or "POINT").strip().upper()
            if light_type not in LIGHT_TYPES:
                raise ActionError("invalid_params", f"light_type must be one of: {', '.join(LIGHT_TYPES)}")
            data = bpy.data.lights.new(name or "Light", type=light_type)
            default_energy = 3.0 if light_type == "SUN" else 1000.0
            energy = params.get("energy")
            if energy is not None:
                if (
                    isinstance(energy, bool)
                    or not isinstance(energy, (int, float))
                    or not math.isfinite(float(energy))
                    or float(energy) < 0
                ):
                    raise ActionError("invalid_params", "energy must be a non-negative number")
                default_energy = float(energy)
            data.energy = default_energy
            if params.get("light_color") is not None:
                data.color = _rgba(params["light_color"], "light_color")[:3]
            obj = bpy.data.objects.new(name or data.name, data)
            scene.collection.objects.link(obj)
            obj.location = location
            obj.rotation_mode = "XYZ"
            obj.rotation_euler = rotation
            obj.scale = scale
        else:  # EMPTY
            obj = bpy.data.objects.new(name or "Empty", None)
            obj.empty_display_size = 0.5
            scene.collection.objects.link(obj)
            obj.location = location
            obj.rotation_mode = "XYZ"
            obj.rotation_euler = rotation
            obj.scale = scale

        if name and obj.name != name:
            obj.name = name
        if material is not None:
            if len(obj.data.materials) == 0:
                obj.data.materials.append(material)
            else:
                obj.data.materials[0] = material
        self._mark_dirty()
        self._push_undo("add object")
        return self._object_get({"name": obj.name})

    def _object_update(self, params: dict) -> dict:
        obj = _get_object(str(params.get("name", "")))
        # Validate every provided field before mutating anything.
        updates = {}
        if "location" in params and params["location"] is not None:
            updates["location"] = _vec3(params["location"], "location")
        if "rotation_degrees" in params and params["rotation_degrees"] is not None:
            updates["rotation_euler"] = tuple(math.radians(v) for v in _vec3(params["rotation_degrees"], "rotation_degrees"))
        if "scale" in params and params["scale"] is not None:
            updates["scale"] = _vec3(params["scale"], "scale")
        dimensions = None
        if "dimensions" in params and params["dimensions"] is not None:
            dimensions = _vec3(params["dimensions"], "dimensions")
            if any(v < 0 for v in dimensions):
                raise ActionError("invalid_params", "dimensions must be non-negative")
        if "hide_render" in params and params["hide_render"] is not None:
            updates["hide_render"] = bool(params["hide_render"])
        if "hide_viewport" in params and params["hide_viewport"] is not None:
            updates["hide_viewport"] = bool(params["hide_viewport"])
        lens = None
        if "lens" in params and params["lens"] is not None:
            if obj.type != "CAMERA":
                raise ActionError("not_a_camera", f"{obj.name} is a {obj.type}, not a CAMERA")
            lens = params["lens"]
            if isinstance(lens, bool) or not isinstance(lens, (int, float)) or not (1.0 <= float(lens) <= 500.0):
                raise ActionError("invalid_params", "lens must be between 1 and 500 mm")
            lens = float(lens)
        energy = None
        if "energy" in params and params["energy"] is not None:
            if obj.type != "LIGHT":
                raise ActionError("not_a_light", f"{obj.name} is a {obj.type}, not a LIGHT")
            energy = params["energy"]
            if isinstance(energy, bool) or not isinstance(energy, (int, float)) or not math.isfinite(float(energy)) or float(energy) < 0:
                raise ActionError("invalid_params", "energy must be a non-negative number")
            energy = float(energy)
        light_color = None
        if "light_color" in params and params["light_color"] is not None:
            if obj.type != "LIGHT":
                raise ActionError("not_a_light", f"{obj.name} is a {obj.type}, not a LIGHT")
            light_color = _rgba(params["light_color"], "light_color")[:3]

        for attr, value in updates.items():
            setattr(obj, attr, value)
        if dimensions is not None:
            obj.dimensions = dimensions
        if lens is not None:
            obj.data.lens = lens
        if energy is not None:
            obj.data.energy = energy
        if light_color is not None:
            obj.data.color = light_color
        self._mark_dirty()
        self._push_undo("update object")
        return self._object_get({"name": obj.name})

    def _object_delete(self, params: dict) -> dict:
        obj = _get_object(str(params.get("name", "")))
        name = obj.name
        data = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
        data_removed = False
        if data is not None and data.users == 0:
            try:
                bpy.data.batch_remove(ids=(data,))
                data_removed = True
            except Exception:
                data_removed = False
        self._mark_dirty()
        self._push_undo("delete object")
        return {"deleted": name, "data_removed": data_removed}

    # --- materials -----------------------------------------------------------
    def _material_list(self, _params: dict) -> dict:
        materials = [_material_summary(mat) for mat in bpy.data.materials]
        return {"materials": materials, "count": len(materials)}

    def _material_create(self, params: dict) -> dict:
        name = str(params.get("name", "")).strip()
        if not name:
            raise ActionError("invalid_params", "name must not be empty")
        if bpy.data.materials.get(name) is not None:
            raise ActionError("material_exists", f"A material named {name!r} already exists")
        base = _rgba(params.get("base_color", [0.8, 0.8, 0.8, 1.0]), "base_color")
        base_rgba = (
            _unit(base[0], "base_color[0]"),
            _unit(base[1], "base_color[1]"),
            _unit(base[2], "base_color[2]"),
            _unit(base[3], "base_color[3]"),
        )
        metallic = _unit(params.get("metallic", 0.0), "metallic")
        roughness = _unit(params.get("roughness", 0.5), "roughness")
        alpha = _unit(params.get("alpha", 1.0), "alpha")
        emission_color = None
        if params.get("emission_color") is not None:
            emission_color = _rgba(params["emission_color"], "emission_color")[:3]
            for index, value in enumerate(emission_color):
                if value < 0:
                    raise ActionError("invalid_params", f"emission_color[{index}] must be non-negative")
        strength = params.get("emission_strength", 0.0)
        if (
            isinstance(strength, bool)
            or not isinstance(strength, (int, float))
            or not math.isfinite(float(strength))
            or float(strength) < 0
        ):
            raise ActionError("invalid_params", "emission_strength must be a non-negative number")
        strength = float(strength)

        material = bpy.data.materials.new(name)
        material.use_nodes = True
        node = _principled_node(material)
        _set_input(node, "Base Color", (base_rgba[0], base_rgba[1], base_rgba[2], alpha))
        _set_input(node, "Metallic", metallic)
        _set_input(node, "Roughness", roughness)
        _set_input(node, "Alpha", alpha)
        if emission_color is not None:
            _set_input(node, "Emission Color", (emission_color[0], emission_color[1], emission_color[2], 1.0))
        _set_input(node, "Emission Strength", strength)
        material.diffuse_color = (base_rgba[0], base_rgba[1], base_rgba[2], alpha)
        if alpha < 1.0 and hasattr(material, "surface_render_method"):
            try:
                material.surface_render_method = "BLENDED"
            except Exception:
                pass
        self._mark_dirty()
        self._push_undo("create material")
        return _material_summary(material)

    def _material_assign(self, params: dict) -> dict:
        obj = _get_object(str(params.get("object_name", "")))
        material_name = str(params.get("material_name", ""))
        material = bpy.data.materials.get(material_name)
        if material is None:
            raise ActionError("material_not_found", f"Material not found: {material_name}")
        if obj.type != "MESH" or obj.data is None or not hasattr(obj.data, "materials"):
            raise ActionError("not_a_mesh", f"{obj.name} is a {obj.type}; materials can only be assigned to MESH objects")
        if len(obj.data.materials) == 0:
            obj.data.materials.append(material)
        else:
            obj.data.materials[0] = material
        self._mark_dirty()
        self._push_undo("assign material")
        return {"object": obj.name, "material": material.name, "slot": 0}

    # --- render and export ---------------------------------------------------
    def _apply_render_settings(self, scene, params: dict) -> dict:
        engine_param = params.get("engine")
        engine = None
        if engine_param is not None:
            engine = SUPPORTED_ENGINES.get(str(engine_param).strip().upper())
            if engine is None:
                raise ActionError("invalid_engine", "engine must be one of: BLENDER_EEVEE, CYCLES, BLENDER_WORKBENCH")
        camera_name = params.get("camera")
        camera_obj = None
        if camera_name is not None:
            camera_obj = _get_object(str(camera_name))
            if camera_obj.type != "CAMERA":
                raise ActionError("not_a_camera", f"{camera_obj.name} is a {camera_obj.type}, not a CAMERA")
        res_x = params.get("resolution_x")
        res_y = params.get("resolution_y")
        for label, value in (("resolution_x", res_x), ("resolution_y", res_y)):
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or not (16 <= value <= 4096)):
                raise ActionError("invalid_params", f"{label} must be an integer between 16 and 4096")
        samples = params.get("samples")
        if samples is not None and (isinstance(samples, bool) or not isinstance(samples, int) or not (1 <= samples <= 8192)):
            raise ActionError("invalid_params", "samples must be an integer between 1 and 8192")

        if camera_obj is not None:
            scene.camera = camera_obj
        if engine is not None:
            try:
                scene.render.engine = engine
            except Exception as exc:
                raise ActionError("invalid_engine", f"Could not set engine {engine}: {exc}") from exc
        active_engine = scene.render.engine
        if res_x is not None:
            scene.render.resolution_x = int(res_x)
        if res_y is not None:
            scene.render.resolution_y = int(res_y)
        if res_x is not None or res_y is not None:
            scene.render.resolution_percentage = 100
        sample_note = None
        if samples is not None:
            if active_engine == "CYCLES":
                scene.cycles.samples = int(samples)
            elif active_engine == "BLENDER_EEVEE":
                scene.eevee.taa_render_samples = int(samples)
            else:
                sample_note = "samples is not configurable for BLENDER_WORKBENCH"
        return {
            "engine": active_engine,
            "samples": int(samples) if samples is not None and active_engine != "BLENDER_WORKBENCH" else None,
            "sample_note": sample_note,
        }

    def _render_image(self, params: dict) -> dict:
        output = _resolve_output_path(str(params.get("output_path", "")), suffix=".png", label="output_path")
        scene = _scene()
        settings = self._apply_render_settings(scene, params)
        if scene.camera is None:
            raise ActionError("no_camera", "The active scene has no camera; add one or pass camera=<name>.")
        scene.render.image_settings.file_format = "PNG"
        scene.render.filepath = output
        started = time.monotonic()
        try:
            result = bpy.ops.render.render(write_still=True)
        except RuntimeError as exc:
            raise ActionError("render_failed", f"Blender render failed: {exc}") from exc
        elapsed = round(time.monotonic() - started, 3)
        if "FINISHED" not in result or not os.path.isfile(output) or os.path.getsize(output) == 0:
            raise ActionError("render_failed", f"Blender render did not produce {output}")
        self._mark_dirty()
        self._push_undo("render settings")
        percentage = float(scene.render.resolution_percentage) / 100.0
        return {
            "output_path": output,
            "engine": settings["engine"],
            "width": int(round(scene.render.resolution_x * percentage)),
            "height": int(round(scene.render.resolution_y * percentage)),
            "samples": settings["samples"],
            "sample_note": settings["sample_note"],
            "camera": scene.camera.name,
            "elapsed_seconds": elapsed,
            "file_size_bytes": os.path.getsize(output),
        }

    def _export_scene(self, params: dict) -> dict:
        fmt = str(params.get("format", "glb")).strip().lower()
        if fmt not in SUPPORTED_EXPORT_FORMATS:
            raise ActionError("invalid_format", f"format must be one of: {', '.join(SUPPORTED_EXPORT_FORMATS)}")
        extension = {"glb": ".glb", "gltf": ".gltf", "fbx": ".fbx", "obj": ".obj", "stl": ".stl"}[fmt]
        filepath = _resolve_output_path(str(params.get("filepath", "")), suffix=extension, label="filepath")
        selected_only = bool(params.get("selected_only", False))
        apply_modifiers = bool(params.get("apply_modifiers", True))
        try:
            if fmt == "glb":
                operator, kwargs = (
                    bpy.ops.export_scene.gltf,
                    {"filepath": filepath, "export_format": "GLB", "use_selection": selected_only, "export_apply": apply_modifiers},
                )
            elif fmt == "gltf":
                operator, kwargs = (
                    bpy.ops.export_scene.gltf,
                    {
                        "filepath": filepath,
                        "export_format": "GLTF_SEPARATE",
                        "use_selection": selected_only,
                        "export_apply": apply_modifiers,
                    },
                )
            elif fmt == "fbx":
                operator, kwargs = (
                    bpy.ops.export_scene.fbx,
                    {"filepath": filepath, "use_selection": selected_only, "use_mesh_modifiers": apply_modifiers},
                )
            elif fmt == "obj":
                operator, kwargs = (
                    bpy.ops.wm.obj_export,
                    {"filepath": filepath, "export_selected_objects": selected_only, "apply_modifiers": apply_modifiers},
                )
            else:
                operator, kwargs = (
                    bpy.ops.wm.stl_export,
                    {"filepath": filepath, "export_selected_objects": selected_only, "apply_modifiers": apply_modifiers},
                )
            result = operator(**kwargs)
        except RuntimeError as exc:
            raise ActionError("export_failed", f"Blender {fmt} export failed: {exc}") from exc
        if "FINISHED" not in result or not os.path.isfile(filepath) or os.path.getsize(filepath) == 0:
            raise ActionError("export_failed", f"Blender {fmt} export did not produce {filepath}")
        return {
            "filepath": filepath,
            "format": fmt,
            "selected_only": selected_only,
            "apply_modifiers": apply_modifiers,
            "size_bytes": os.path.getsize(filepath),
        }

    # --- Python fallback -----------------------------------------------------
    def _python_execute(self, params: dict) -> dict:
        code = str(params.get("code", ""))
        scene = _scene()
        namespace = {
            "__name__": "__blender_mcp__",
            "bpy": bpy,
            "bmesh": bmesh,
            "mathutils": mathutils,
            "Vector": Vector,
            "Matrix": Matrix,
            "C": bpy.context,
            "D": bpy.data,
            "scene": scene,
            "result": None,
        }
        stdout = io.StringIO()
        stderr = io.StringIO()
        try:
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                try:
                    compiled = compile(code, "<blender-mcp>", "eval")
                except SyntaxError:
                    compiled = compile(code, "<blender-mcp>", "exec")
                    exec(compiled, namespace, namespace)
                    value = namespace.get("result")
                else:
                    value = eval(compiled, namespace, namespace)
        except Exception as exc:
            tail = traceback.format_exc(limit=6)
            raise ActionError("python_runtime_error", f"{type(exc).__name__}: {exc}\n{tail}") from exc
        read_only = bool(params.get("read_only", False))
        if code.strip() and not read_only:
            # Arbitrary Python may have changed data; be conservative so unsaved changes are guarded.
            self._mark_dirty()
            self._push_undo("python")
        return {
            "result": _jsonable(value),
            "stdout": stdout.getvalue(),
            "stderr": stderr.getvalue(),
            "mode": self.mode,
            "read_only": read_only,
        }
