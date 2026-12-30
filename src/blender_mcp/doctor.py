"""Environment diagnostics for `blender-mcp doctor`."""

from __future__ import annotations

import stat
from pathlib import Path
from typing import Any

from .backends import RUNTIME_ADDON_FILES
from .blender_paths import detect_blender_paths
from .bridge import probe_live_instances, read_live_infos
from .config import Config
from .errors import BlenderMcpError
from .files import read_json
from .operations import run_process

ADDON_MODULE = "blender_mcp_bridge"


def _mode_octal(path: Path) -> str | None:
    try:
        return oct(stat.S_IMODE(path.stat().st_mode))
    except OSError:
        return None


def _secure(path: Path) -> bool:
    try:
        return (path.stat().st_mode & 0o077) == 0
    except OSError:
        return False


def _output_tail(text: str, limit: int = 400) -> str:
    return text.strip()[-limit:]


def _app_version(config: Config) -> tuple[str | None, str | None]:
    try:
        cmd, env = config.build_command(["--version"], extra_env=config.bridge_extra_env())
        result = run_process(cmd, env, 25)
    except BlenderMcpError as exc:
        return None, f"{exc.code}: {exc.message}"
    if result.timed_out:
        return None, "version check timed out"
    if result.exit_code != 0:
        return None, f"exit code {result.exit_code}: {_output_tail(result.output)}"
    lines = [line.strip() for line in result.output.splitlines() if line.strip()]
    return (lines[0] if lines else None), None


def _addon_enabled(config: Config, addons_dir: Path) -> bool | None:
    """Ask Blender whether the add-on is enabled in the user preferences (read-only)."""
    code = f"import bpy; print('BLENDER_MCP_ADDON_ENABLED=' + str('{ADDON_MODULE}' in bpy.context.preferences.addons))"
    extra_env = config.bridge_extra_env()
    extra_env.setdefault("BLENDER_USER_SCRIPTS", str(addons_dir.parent))
    try:
        cmd, env = config.build_command(
            ["-b", "--python-exit-code", "1", "--python-expr", code],
            extra_env=extra_env,
        )
        result = run_process(cmd, env, 40)
    except BlenderMcpError:
        return None
    if result.timed_out or result.exit_code != 0:
        return None
    if "BLENDER_MCP_ADDON_ENABLED=True" in result.output:
        return True
    if "BLENDER_MCP_ADDON_ENABLED=False" in result.output:
        return False
    return None


def run_doctor(config: Config) -> dict[str, Any]:
    version, version_error = _app_version(config)
    try:
        choice = config.runtime_choice
        runtime_kind, runtime_label = choice.kind, choice.label
    except BlenderMcpError:
        runtime_kind, runtime_label = "not_found", "not found"
    checks: list[dict[str, Any]] = []
    checks.append(
        {
            "name": "blender_responds",
            "status": "pass" if version else "fail",
            "detail": f"{version} via {runtime_label}" if version else (version_error or "no output"),
        }
    )

    live_token_present = config.live_token_path.exists()
    live_token_secure = _secure(config.live_token_path) if live_token_present else None
    if live_token_present:
        checks.append(
            {
                "name": "live_token_permissions",
                "status": "pass" if live_token_secure else "fail",
                "detail": "0600" if live_token_secure else f"mode {_mode_octal(config.live_token_path)}; run install-bridge to repair",
            }
        )

    infos = read_live_infos(config)
    probes = probe_live_instances(config)
    live_ports = {probe.info.port for probe in probes}
    live_instances = [{"port": info.port, "filepath": info.filepath or None, "reachable": info.port in live_ports} for info in infos]
    info = infos[0] if infos else None
    if not infos:
        live_status = "not running (no live discovery files)"
        live_ok = True
    elif probes:
        if len(probes) == 1:
            live_status = f"reachable on 127.0.0.1:{probes[0].info.port} (file: {probes[0].info.filepath or 'unsaved'})"
        else:
            live_status = (
                f"{len(probes)} live Blender windows reachable (ports {', '.join(str(p.info.port) for p in probes)}); "
                "set BLENDER_MCP_LIVE_FILE to choose one"
            )
        live_ok = True
    else:
        live_status = "stale live discovery; bridge is not answering (will fall back to headless)"
        live_ok = False
    checks.append({"name": "live_bridge", "status": "pass" if live_ok else "warn", "detail": live_status})

    http_token_present = config.http_token_path.exists()
    if http_token_present:
        checks.append(
            {
                "name": "http_token_permissions",
                "status": "pass" if _secure(config.http_token_path) else "fail",
                "detail": "0600" if _secure(config.http_token_path) else f"mode {_mode_octal(config.http_token_path)}",
            }
        )

    runtime_main = config.runtime_dir / "headless_main.py"
    runtime_addon = [name for name in RUNTIME_ADDON_FILES if (config.runtime_dir / ADDON_MODULE / name).exists()]
    runtime_ok = runtime_main.exists() and len(runtime_addon) == len(RUNTIME_ADDON_FILES)
    checks.append(
        {
            "name": "runtime_scripts",
            "status": "pass" if runtime_ok else "info",
            "detail": (
                f"headless_main.py {'present' if runtime_main.exists() else 'missing'}; "
                f"add-on modules {len(runtime_addon)}/{len(RUNTIME_ADDON_FILES)}"
            ),
        }
    )

    # Add-on directory: explicit override, else ask the selected Blender (Flatpak or native).
    addons_dir: Path | None = config.addons_dir
    path_source = "explicit override" if addons_dir is not None else None
    path_error: str | None = None
    if addons_dir is None and version:
        paths = detect_blender_paths(config)
        path_source = paths.get("source")
        path_error = paths.get("blender_error")
        if paths.get("addons_dir"):
            addons_dir = Path(paths["addons_dir"])
    addon_dir = (addons_dir / ADDON_MODULE) if addons_dir else None
    addon_present = bool(addon_dir and (addon_dir / "__init__.py").exists())
    enabled: bool | None = None
    if addon_present and addon_dir is not None and version:
        enabled = _addon_enabled(config, addons_dir)  # type: ignore[arg-type]
    if addons_dir is None:
        addon_status = "warn"
        addon_detail = (
            "could not detect the add-ons directory"
            + (f" ({path_error})" if path_error else "")
            + "; set BLENDER_MCP_ADDONS_DIR or run `blender-mcp install-bridge`"
        )
    elif not addon_present:
        addon_status = "warn"
        addon_detail = f"not installed at {addon_dir}; run `blender-mcp install-bridge`"
    elif enabled is True:
        addon_status = "pass"
        addon_detail = f"installed at {addon_dir}; enabled in Blender preferences"
    elif enabled is False:
        addon_status = "warn"
        addon_detail = f"installed at {addon_dir}; not enabled in Blender preferences"
    else:
        addon_status = "info"
        addon_detail = f"installed at {addon_dir}; enabled state could not be read"
    checks.append({"name": "addon", "status": addon_status, "detail": addon_detail})

    headless_files: list[dict[str, Any]] = []
    for ready_path in sorted(config.config_dir.glob("headless*.ready")):
        ready = read_json(ready_path)
        if ready and ready.get("service") == "blender-mcp":
            headless_files.append(
                {
                    "file": ready_path.name,
                    "port": ready.get("port"),
                    "filepath": ready.get("filepath") or None,
                    "note": "A ready file exists; it may belong to another MCP server process or be stale.",
                }
            )

    return {
        "ok": not any(check["status"] == "fail" for check in checks),
        "service": "blender-mcp",
        "config_dir": str(config.config_dir),
        "backend_setting": config.backend,
        "runtime_setting": config.runtime,
        "runtime": {"kind": runtime_kind, "label": runtime_label, "uses_flatpak": config.uses_flatpak()},
        "config_file": config.file,
        "flatpak_app": config.flatpak_app,
        "custom_command": bool(config.cmd_override),
        "blender_version": version,
        "blender_error": version_error,
        "addon": {
            "installed": addon_present,
            "dir": str(addon_dir) if addon_dir else None,
            "addons_dir": str(addons_dir) if addons_dir else None,
            "source": path_source,
            "detection_error": path_error,
            "enabled": enabled,
        },
        "live": {
            "reachable": bool(probes),
            "discovery_present": bool(infos),
            "filepath": info.filepath if info else None,
            "port": info.port if info else None,
            "instances": live_instances,
            "token_present": live_token_present,
            "token_secure": live_token_secure,
        },
        "headless": {"ready_files": headless_files},
        "http": {
            "token_file": str(config.http_token_path),
            "token_present": http_token_present,
            "token_secure": _secure(config.http_token_path) if http_token_present else None,
        },
        "checks": checks,
    }
