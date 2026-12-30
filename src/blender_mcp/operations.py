"""Typed operations layered over the Blender bridge, with host-side output checks."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import signal
import struct
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .backends import BackendManager, stage_runtime
from .errors import BlenderMcpError
from .files import atomic_write_text, read_json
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


def _safe_backup_label(label: str | None) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", (label or "").strip()).strip("-._")
    return cleaned[:48]


def backup_file(manager: BackendManager, label: str | None, backend: str) -> dict[str, Any]:
    """Snapshot the current in-memory Blender session (including unsaved edits) into the backups folder."""
    resolved = manager.resolve(backend)
    state = resolved.request("state")
    current = state.get("filepath") or ""
    stem = Path(current).stem if current else "unsaved"
    safe_label = _safe_backup_label(label)
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    backup_dir = manager.config.backups_dir / "files"
    backup_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(backup_dir, 0o700)
    except OSError:
        pass
    base = f"{stem}-{stamp}" + (f"-{safe_label}" if safe_label else "")
    target = backup_dir / f"{base}.blend"
    counter = 1
    while target.exists():
        counter += 1
        target = backup_dir / f"{base}-{counter}.blend"
    snapshot = resolved.request("file.snapshot", {"path": str(target)})
    if not target.exists() or target.stat().st_size == 0:
        raise BlenderMcpError("backup_failed", f"Blender did not write the backup snapshot {target}.")
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return {
        "path": str(target),
        "size_bytes": target.stat().st_size,
        "source_file": current or None,
        "scene": state.get("scene"),
        "label": safe_label or None,
        "snapshot_selected_objects": snapshot.get("selected_objects", []),
        "backend": resolved.mode,
    }


def _run_live_worker(
    manager: BackendManager,
    resolved,
    *,
    action: str,
    params: dict[str, Any],
    render_settings: dict[str, Any] | None,
    timeout: float,
    timed_out_code: str,
    failed_code: str,
) -> dict[str, Any]:
    """Snapshot the live scene to a temp .blend, then render/export it in a background Blender process.

    The live GUI's main thread only does a quick save-copy; the heavy work runs in a separate
    `blender -b` process, so Blender's UI and the bridge stay responsive.
    """
    cfg = manager.config
    state = resolved.request("state")
    current = state.get("filepath") or None
    token = uuid.uuid4().hex[:10]
    worker_dir = cfg.config_dir / "worker"
    worker_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(worker_dir, 0o700)
    except OSError:
        pass
    snapshot_path = None
    if current:
        source_dir = Path(current).parent
        if source_dir.is_dir() and os.access(source_dir, os.W_OK):
            snapshot_path = source_dir / f".{Path(current).stem}.mcp-snapshot-{token}.blend"
    if snapshot_path is None:
        snapshot_path = worker_dir / f"snapshot-{token}.blend"
    job_path = worker_dir / f"job-{token}.json"
    result_path = worker_dir / f"result-{token}.json"
    snapshot_params: dict[str, Any] = {"path": str(snapshot_path)}
    if render_settings is not None:
        snapshot_params["render_settings"] = render_settings
    try:
        snapshot = resolved.request("file.snapshot", snapshot_params)
        job = {
            "action": action,
            "params": params,
            "result_path": str(result_path),
            "selected_objects": snapshot.get("selected_objects") or [],
        }
        atomic_write_text(job_path, json.dumps(job, indent=2), mode=0o600)
        runtime = stage_runtime(cfg)
        args = [
            "-b",
            # Never load user preferences/add-ons in the worker: otherwise the bridge add-on would
            # register a second time, overwrite live.json, and remove it on worker exit.
            "--factory-startup",
            str(snapshot_path),
            "--python-exit-code",
            "1",
            "--python",
            str(runtime / "worker_main.py"),
            "--",
            str(job_path),
        ]
        cmd, env = cfg.build_command(args, extra_env=cfg.bridge_extra_env())
        proc = run_process(cmd, env, timeout)
        if proc.timed_out:
            raise BlenderMcpError(
                timed_out_code,
                f"The background Blender worker did not finish within {timeout:g}s and was stopped.",
                details={"output": proc.output, "background_worker": True},
            )
        data = read_json(result_path)
        if not data:
            raise BlenderMcpError(
                failed_code,
                f"The background Blender worker exited with code {proc.exit_code} without a result.",
                details={"output": proc.output, "background_worker": True},
            )
        if not data.get("ok", False):
            error = data.get("error") or {}
            raise BlenderMcpError(
                str(error.get("code", failed_code)),
                str(error.get("message", "The background Blender worker reported an error.")),
                details={"output": proc.output, "background_worker": True},
            )
        result = dict(data.get("result") or {})
        result["background_worker"] = True
        result["execution"] = "background_worker"
        result["snapshot_used"] = True
        return result
    finally:
        for path in (snapshot_path, snapshot_path.with_suffix(".blend1"), job_path, result_path):
            try:
                path.unlink()
            except OSError:
                pass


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
    execution: str = "worker",
) -> dict[str, Any]:
    timeout = _bounded_seconds(timeout_seconds, "timeout_seconds", 1, 1800)
    if execution not in ("worker", "main_thread"):
        raise BlenderMcpError("invalid_params", "execution must be 'worker' or 'main_thread'")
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
    if resolved.mode == "live" and execution == "worker":
        settings = {key: value for key, value in params.items() if key != "output_path"}
        result = _run_live_worker(
            manager,
            resolved,
            action="render.image",
            params=params,
            render_settings=settings,
            timeout=timeout,
            timed_out_code="render_timed_out",
            failed_code="render_failed",
        )
    else:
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
        if resolved.mode == "live":
            result["execution"] = "main_thread"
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
    execution: str = "worker",
) -> dict[str, Any]:
    timeout = _bounded_seconds(timeout_seconds, "timeout_seconds", 1, 1800)
    if execution not in ("worker", "main_thread"):
        raise BlenderMcpError("invalid_params", "execution must be 'worker' or 'main_thread'")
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
    export_params = {
        "filepath": str(target),
        "format": fmt,
        "selected_only": selected_only,
        "apply_modifiers": apply_modifiers,
    }
    if resolved.mode == "live" and execution == "worker":
        result = _run_live_worker(
            manager,
            resolved,
            action="export.scene",
            params=export_params,
            render_settings=None,
            timeout=timeout,
            timed_out_code="export_timed_out",
            failed_code="export_failed",
        )
    else:
        try:
            result = resolved.request("export.scene", export_params, timeout=timeout + 5.0)
        except BlenderMcpError as exc:
            if exc.code == "bridge_timeout":
                raise BlenderMcpError(
                    "export_timed_out",
                    f"Blender did not finish the export within {timeout:g}s. It may still be exporting; check Blender.",
                ) from exc
            raise
        if resolved.mode == "live":
            result["execution"] = "main_thread"
    if not target.exists() or target.stat().st_size == 0:
        raise BlenderMcpError("export_failed", f"Blender export did not produce {target}.", details={"bridge_result": result})
    result["filepath"] = str(target)
    result["format"] = fmt
    result["file_size_bytes"] = target.stat().st_size
    result["backend"] = resolved.mode
    return result


def execute_python(manager: BackendManager, code: str, timeout_seconds: float, backend: str, read_only: bool = False) -> dict[str, Any]:
    timeout = _bounded_seconds(timeout_seconds, "timeout_seconds", 1, 600)
    resolved = manager.resolve(backend)
    try:
        result = resolved.request("python.execute", {"code": code, "read_only": bool(read_only)}, timeout=timeout)
    except BlenderMcpError as exc:
        if exc.code == "bridge_timeout":
            raise BlenderMcpError(
                "python_timed_out",
                f"Python code did not finish within {timeout:g}s. Blender may be stuck in the script.",
            ) from exc
        raise
    result["backend"] = resolved.mode
    return result
