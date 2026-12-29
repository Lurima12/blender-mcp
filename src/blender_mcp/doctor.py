"""Environment diagnostics for `blender-mcp doctor`."""

from __future__ import annotations

import stat
from pathlib import Path
from typing import Any

from .backends import RUNTIME_ADDON_FILES
from .bridge import probe_live, read_live_info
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


def _addon_enabled(config: Config) -> bool | None:
    """Ask Blender whether the add-on is enabled in the user preferences (read-only)."""
    code = f"import bpy; print('BLENDER_MCP_ADDON_ENABLED=' + str('{ADDON_MODULE}' in bpy.context.preferences.addons))"
    extra_env = config.bridge_extra_env()
    extra_env.setdefault("BLENDER_USER_SCRIPTS", str(config.addons_dir.parent))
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
    checks: list[dict[str, Any]] = []
    checks.append(
        {
            "name": "blender_responds",
            "status": "pass" if version else "fail",
            "detail": version or version_error or "no output",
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

    info = read_live_info(config)
    probe = probe_live(config)
    if info is None:
        live_status = "not running (no live.json)"
        live_ok = True
    elif probe is not None:
        live_status = f"reachable on 127.0.0.1:{info.port} (file: {info.filepath or 'unsaved'})"
        live_ok = True
    else:
        live_status = "stale live.json; bridge is not answering (will fall back to headless)"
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

    addon_present = (config.addon_dir / "__init__.py").exists()
    enabled: bool | None = None
    if addon_present and version:
        enabled = _addon_enabled(config)
    if not addon_present:
        addon_status = "warn"
        addon_detail = f"not installed at {config.addon_dir}; run `blender-mcp install-bridge`"
    elif enabled is True:
        addon_status = "pass"
        addon_detail = f"installed at {config.addon_dir}; enabled in Blender preferences"
    elif enabled is False:
        addon_status = "warn"
        addon_detail = f"installed at {config.addon_dir}; not enabled in Blender preferences"
    else:
        addon_status = "info"
        addon_detail = f"installed at {config.addon_dir}; enabled state could not be read"
    checks.append({"name": "addon", "status": addon_status, "detail": addon_detail})

    ready = read_json(config.headless_ready_path)
    headless_info: dict[str, Any] | None = None
    if ready and ready.get("service") == "blender-mcp":
        headless_info = {
            "port": ready.get("port"),
            "filepath": ready.get("filepath") or None,
            "note": "A ready file exists; it may belong to another MCP server process or be stale.",
        }

    return {
        "ok": not any(check["status"] == "fail" for check in checks),
        "service": "blender-mcp",
        "config_dir": str(config.config_dir),
        "backend_setting": config.backend,
        "config_file": config.file,
        "flatpak_app": config.flatpak_app,
        "custom_command": bool(config.cmd_override),
        "blender_version": version,
        "blender_error": version_error,
        "addon": {"installed": addon_present, "dir": str(config.addon_dir), "enabled": enabled},
        "live": {
            "reachable": probe is not None,
            "discovery_present": info is not None,
            "filepath": info.filepath if info else None,
            "port": info.port if info else None,
            "token_present": live_token_present,
            "token_secure": live_token_secure,
        },
        "headless": {"ready_file": headless_info},
        "http": {
            "token_file": str(config.http_token_path),
            "token_present": http_token_present,
            "token_secure": _secure(config.http_token_path) if http_token_present else None,
        },
        "checks": checks,
    }
