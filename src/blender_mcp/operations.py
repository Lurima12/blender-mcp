"""Typed operations layered over the Blender bridge, with host-side output checks."""

from __future__ import annotations

import os
import signal
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .backends import BackendManager
from .errors import BlenderMcpError
from .paths import EXPORT_EXTENSIONS, resolve_export_output, resolve_render_output, truncate_output


@dataclass
class ProcessResult:
    exit_code: int
    output: str
    timed_out: bool


def run_process(cmd: list[str], env: dict[str, str], timeout: float, *, cwd: Path | None = None) -> ProcessResult:
    """Run a Blender subprocess in its own process group and capture combined output."""
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            cwd=str(cwd) if cwd else None,
            start_new_session=True,
        )
    except FileNotFoundError as exc:
        raise BlenderMcpError(
            "app_not_found",
            f"Executable not found: {cmd[0]}",
            hint="Install Flatpak and Blender, or set BLENDER_MCP_BLENDER_CMD.",
        ) from exc
    except OSError as exc:
        raise BlenderMcpError("app_launch_failed", f"Could not launch {cmd[0]}: {exc}") from exc
    timed_out = False
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError, OSError):
            proc.terminate()
        try:
            out, _ = proc.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                proc.kill()
            out, _ = proc.communicate()
    return ProcessResult(proc.returncode if proc.returncode is not None else -1, truncate_output(out or ""), timed_out)


def _bounded_seconds(value: float, name: str, minimum: float, maximum: float) -> float:
    try:
        seconds = float(value)
    except (TypeError, ValueError) as exc:
        raise BlenderMcpError("invalid_params", f"{name} must be a number of seconds") from exc
    if not (minimum <= seconds <= maximum):
        raise BlenderMcpError("invalid_params", f"{name} must be between {minimum:g} and {maximum:g} seconds")
    return seconds


def _png_dimensions(path: Path) -> tuple[int, int] | None:
    try:
        with open(path, "rb") as handle:
            header = handle.read(24)
    except OSError:
        return None
    if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", header[16:24])
    return int(width), int(height)


def get_state(manager: BackendManager, backend: str) -> dict[str, Any]:
    return manager.get_state(backend)


def open_file(manager: BackendManager, path: str, discard_unsaved: bool, backend: str) -> dict[str, Any]:
    resolved = manager.open_file(path, backend, discard_unsaved)
    state = manager.get_state(backend)
    state["opened"] = True
    state["filepath"] = state.get("filepath") or resolved.request("state").get("filepath", "")
    return state


def save_file(manager: BackendManager, path: str | None, backend: str) -> dict[str, Any]:
    return manager.save_file(path, backend)


# --- scenes ----------------------------------------------------------------------------


def list_scenes(manager: BackendManager, backend: str) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    result = resolved.request("scene.list")
    result["backend"] = resolved.mode
    return result


def create_scene(manager: BackendManager, name: str, backend: str) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    result = resolved.request("scene.create", {"name": name})
    result["backend"] = resolved.mode
    return result


def set_scene(manager: BackendManager, name: str, backend: str) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    result = resolved.request("scene.set", {"name": name})
    result["backend"] = resolved.mode
    return result


# --- objects ---------------------------------------------------------------------------


def list_objects(manager: BackendManager, object_type: str | None, backend: str) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    params: dict[str, Any] = {}
    if object_type:
        params["object_type"] = object_type
    result = resolved.request("object.list", params)
    result["backend"] = resolved.mode
    return result


def get_object(manager: BackendManager, name: str, backend: str) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    result = resolved.request("object.get", {"name": name})
    result["backend"] = resolved.mode
    return result


def add_object(manager: BackendManager, params: dict[str, Any], backend: str) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    result = resolved.request("object.add", params)
    result["backend"] = resolved.mode
    return result


def update_object(manager: BackendManager, params: dict[str, Any], backend: str) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    result = resolved.request("object.update", params)
    result["backend"] = resolved.mode
    return result


def delete_object(manager: BackendManager, name: str, backend: str) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    result = resolved.request("object.delete", {"name": name})
    result["backend"] = resolved.mode
    return result


# --- materials -------------------------------------------------------------------------


def list_materials(manager: BackendManager, backend: str) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    result = resolved.request("material.list")
    result["backend"] = resolved.mode
    return result


def create_material(manager: BackendManager, params: dict[str, Any], backend: str) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    result = resolved.request("material.create", params)
    result["backend"] = resolved.mode
    return result


def assign_material(manager: BackendManager, object_name: str, material_name: str, backend: str) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    result = resolved.request("material.assign", {"object_name": object_name, "material_name": material_name})
    result["backend"] = resolved.mode
    return result


# --- render, export, python ------------------------------------------------------------


def render_image(
    manager: BackendManager,
    *,
    output_path: str,
    camera: str | None,
    engine: str | None,
    resolution_x: int | None,
    resolution_y: int | None,
    samples: int | None,
    timeout_seconds: float,
    backend: str,
) -> dict[str, Any]:
    timeout = _bounded_seconds(timeout_seconds, "timeout_seconds", 1, 1800)
    resolved = manager.resolve(backend)
    state = resolved.request("state")
    output = resolve_render_output(output_path, state.get("filepath") or None, manager.config)
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        output.unlink()
    except FileNotFoundError:
        pass
    params: dict[str, Any] = {"output_path": str(output)}
    if camera is not None:
        params["camera"] = camera
    if engine is not None:
        params["engine"] = engine
    if resolution_x is not None:
        params["resolution_x"] = resolution_x
    if resolution_y is not None:
        params["resolution_y"] = resolution_y
    if samples is not None:
        params["samples"] = samples
    try:
        result = resolved.request("render.image", params, timeout=timeout + 5.0)
    except BlenderMcpError as exc:
        if exc.code == "bridge_timeout":
            raise BlenderMcpError(
                "render_timed_out",
                f"Blender did not finish the render within {timeout:g}s. It may still be rendering; check Blender.",
            ) from exc
        if exc.code == "internal_error" and "no camera" in exc.message.lower():
            raise BlenderMcpError("no_camera", "The active scene has no camera; add one or pass camera=<name>.") from exc
        raise
    dimensions = _png_dimensions(output) if output.exists() else None
    if dimensions is None or not output.exists() or output.stat().st_size == 0:
        try:
            output.unlink()
        except OSError:
            pass
        raise BlenderMcpError(
            "render_failed",
            f"Blender did not produce a valid PNG at {output}.",
            details={"bridge_result": result},
        )
    result["output_path"] = str(output)
    result["width"] = dimensions[0]
    result["height"] = dimensions[1]
    result["file_size_bytes"] = output.stat().st_size
    result["backend"] = resolved.mode
    return result


def export_scene(
    manager: BackendManager,
    *,
    filepath: str,
    fmt: str,
    selected_only: bool,
    apply_modifiers: bool,
    timeout_seconds: float,
    backend: str,
) -> dict[str, Any]:
    timeout = _bounded_seconds(timeout_seconds, "timeout_seconds", 1, 1800)
    fmt = (fmt or "glb").strip().lower()
    if fmt not in EXPORT_EXTENSIONS:
        raise BlenderMcpError("invalid_format", f"format must be one of: {', '.join(EXPORT_EXTENSIONS)}")
    resolved = manager.resolve(backend)
    state = resolved.request("state")
    target = resolve_export_output(filepath, state.get("filepath") or None, manager.config, fmt)
    target.parent.mkdir(parents=True, exist_ok=True)
    for stale in (target, target.with_suffix(".bin") if fmt == "gltf" else target):
        try:
            stale.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass
    try:
        result = resolved.request(
            "export.scene",
            {"filepath": str(target), "format": fmt, "selected_only": selected_only, "apply_modifiers": apply_modifiers},
            timeout=timeout + 5.0,
        )
    except BlenderMcpError as exc:
        if exc.code == "bridge_timeout":
            raise BlenderMcpError(
                "export_timed_out",
                f"Blender did not finish the export within {timeout:g}s. It may still be exporting; check Blender.",
            ) from exc
        raise
    if not target.exists() or target.stat().st_size == 0:
        raise BlenderMcpError("export_failed", f"Blender export did not produce {target}.", details={"bridge_result": result})
    result["filepath"] = str(target)
    result["format"] = fmt
    result["file_size_bytes"] = target.stat().st_size
    result["backend"] = resolved.mode
    return result


def execute_python(manager: BackendManager, code: str, timeout_seconds: float, backend: str) -> dict[str, Any]:
    timeout = _bounded_seconds(timeout_seconds, "timeout_seconds", 1, 600)
    resolved = manager.resolve(backend)
    try:
        result = resolved.request("python.execute", {"code": code}, timeout=timeout)
    except BlenderMcpError as exc:
        if exc.code == "bridge_timeout":
            raise BlenderMcpError(
                "python_timed_out",
                f"Python code did not finish within {timeout:g}s. Blender may be stuck in the script.",
            ) from exc
        raise
    result["backend"] = resolved.mode
    return result
