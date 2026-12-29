"""Detect the selected Blender's user scripts/add-ons directory at runtime (Flatpak or native)."""

from __future__ import annotations

import json
from pathlib import Path

from .config import Config
from .errors import BlenderMcpError
from .files import atomic_write_json, read_json
from .operations import run_process

MARKER = "BLENDER_MCP_PATHS="
DETECT_CODE = (
    "import bpy, json; "
    "print('BLENDER_MCP_PATHS=' + json.dumps({"
    "'scripts_dir': bpy.utils.user_resource('SCRIPTS'), "
    "'blender_version': bpy.app.version_string, "
    "'version': list(bpy.app.version)}))"
)


def parse_paths_output(output: str) -> dict | None:
    for line in reversed(output.splitlines()):
        line = line.strip()
        if not line.startswith(MARKER):
            continue
        try:
            data = json.loads(line[len(MARKER) :])
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
        scripts_dir = data.get("scripts_dir")
        if not isinstance(scripts_dir, str) or not scripts_dir.strip():
            return None
        scripts = Path(scripts_dir).expanduser()
        if not scripts.is_absolute():
            return None
        return {
            "scripts_dir": str(scripts),
            "addons_dir": str(scripts / "addons"),
            "blender_version": str(data.get("blender_version", "")),
            "version": data.get("version"),
        }
    return None


def detect_blender_paths(config: Config) -> dict:
    """Ask the selected Blender for its user scripts dir; fall back to the cached result on failure."""
    extra_env = config.bridge_extra_env()
    cached = read_json(config.paths_cache_path)
    error_text: str | None = None
    try:
        cmd, env = config.build_command(
            ["-b", "--python-exit-code", "1", "--python-expr", DETECT_CODE],
            extra_env=extra_env,
        )
        proc = run_process(cmd, env, 45.0)
        if proc.timed_out:
            error_text = "Blender path query timed out"
        elif proc.exit_code != 0:
            error_text = f"Blender path query exited with code {proc.exit_code}: {proc.output[-500:]}"
        else:
            parsed = parse_paths_output(proc.output)
            if parsed:
                result = {**parsed, "source": "detected", "runtime": config.runtime_label(), "blender_error": None}
                try:
                    atomic_write_json(config.paths_cache_path, result, mode=0o644)
                except OSError:
                    pass
                return result
            error_text = "Blender path query produced no marker line"
    except BlenderMcpError as exc:
        error_text = f"{exc.code}: {exc.message}"
    if cached and cached.get("addons_dir") and cached.get("scripts_dir"):
        return {
            "scripts_dir": str(cached["scripts_dir"]),
            "addons_dir": str(cached["addons_dir"]),
            "blender_version": str(cached.get("blender_version", "")),
            "version": cached.get("version"),
            "source": "cache",
            "runtime": config.runtime_label(),
            "blender_error": error_text,
        }
    return {
        "scripts_dir": None,
        "addons_dir": None,
        "blender_version": None,
        "version": None,
        "source": None,
        "runtime": config.runtime_label(),
        "blender_error": error_text or "Blender did not report a scripts directory",
    }


def resolve_addons_dir(config: Config, *, required: bool = True) -> Path | None:
    """Return the add-ons directory for the selected Blender, or the explicit override."""
    if config.addons_dir is not None:
        return config.addons_dir
    info = detect_blender_paths(config)
    if info.get("addons_dir"):
        return Path(info["addons_dir"])
    if required:
        detail = info.get("blender_error") or "unknown error"
        raise BlenderMcpError(
            "addon_path_detection_failed",
            "Could not ask Blender where its user add-ons live.",
            hint=(
                "Make sure the selected Blender (Flatpak or native) starts, or set BLENDER_MCP_ADDONS_DIR "
                "to the add-ons directory (for example <scripts>/addons)."
            ),
            details={"output": detail},
        )
    return None
