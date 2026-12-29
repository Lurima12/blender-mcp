"""Installer for the live Blender add-on bridge."""

from __future__ import annotations

import datetime as dt
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .backends import addon_sources, stage_runtime
from .blender_paths import resolve_addons_dir
from .config import Config
from .errors import BlenderMcpError
from .files import atomic_write_text, ensure_dir, ensure_token
from .operations import run_process

ADDON_MODULE = "blender_mcp_bridge"
NEXT_STEP_RUNNING = (
    "Blender is currently running. Close and restart it, then open Edit > Preferences > Add-ons and make sure "
    "'Blender MCP Bridge' is enabled if the bridge does not start automatically."
)
NEXT_STEP_ENABLED = (
    "Start Blender. The add-on is already enabled; the bridge starts automatically and prints "
    "'Blender MCP Bridge: live bridge listening' in the terminal or Info editor console."
)
NEXT_STEP_MANUAL = "Start Blender, open Edit > Preferences > Add-ons, enable 'Blender MCP Bridge', and restart Blender."


def _blender_running(config: Config) -> bool:
    if not config.uses_flatpak():
        proc = subprocess.run(["pgrep", "-x", "blender"], capture_output=True, text=True, check=False)
        return proc.returncode == 0
    if not shutil.which("flatpak"):
        return False
    try:
        proc = subprocess.run(
            ["flatpak", "ps", "--columns=application"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    apps = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    return config.flatpak_app in apps


def _enable_via_blender(config: Config, addons_dir: Path) -> None:
    code = (
        "import bpy; "
        f"bpy.ops.preferences.addon_enable(module='{ADDON_MODULE}'); "
        f"print('BLENDER_MCP_ADDON_ENABLED=' + str('{ADDON_MODULE}' in bpy.context.preferences.addons)); "
        "bpy.ops.wm.save_userpref()"
    )
    extra_env = config.bridge_extra_env()
    extra_env.setdefault("BLENDER_USER_SCRIPTS", str(addons_dir.parent))
    cmd, env = config.build_command(
        ["-b", "--python-exit-code", "1", "--python-expr", code],
        extra_env=extra_env,
    )
    proc = run_process(cmd, env, 90.0)
    if proc.timed_out:
        raise BlenderMcpError("addon_enable_failed", "Blender timed out while enabling the add-on.", details={"output": proc.output})
    if proc.exit_code != 0 or "BLENDER_MCP_ADDON_ENABLED=True" not in proc.output:
        raise BlenderMcpError(
            "addon_enable_failed",
            f"Blender could not enable the add-on automatically (exit code {proc.exit_code}).",
            hint="Start Blender, open Edit > Preferences > Add-ons, enable 'Blender MCP Bridge', and restart Blender.",
            details={"output": proc.output},
        )


def install_bridge(config: Config, *, enable: bool = True) -> dict[str, Any]:
    ensure_dir(config.config_dir, 0o700)
    stage_runtime(config)
    token = ensure_token(config.live_token_path)  # noqa: F841 (must exist with mode 0600)

    sources = addon_sources()
    addons_dir = resolve_addons_dir(config)
    assert addons_dir is not None  # required=True above
    dest = addons_dir / ADDON_MODULE
    existing: dict[str, str] = {}
    if dest.is_dir():
        for path in sorted(dest.rglob("*")):
            if path.is_file():
                try:
                    existing[path.relative_to(dest).as_posix()] = path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    existing[path.relative_to(dest).as_posix()] = "<binary>"
    same = dest.is_dir() and existing == sources
    backup_path: Path | None = None
    if dest.exists() and not same:
        stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
        backup_root = ensure_dir(config.backups_dir, 0o700) / f"blender-mcp-{stamp}"
        suffix = 1
        while backup_root.exists():
            suffix += 1
            backup_root = config.backups_dir / f"blender-mcp-{stamp}-{suffix}"
        backup_root.mkdir(parents=True, exist_ok=False)
        shutil.copytree(dest, backup_root / ADDON_MODULE)
        backup_path = backup_root
        shutil.rmtree(dest)
    if not same:
        addons_dir.mkdir(parents=True, exist_ok=True)
        for relative, text in sources.items():
            atomic_write_text(dest / relative, text, mode=0o644)

    running = _blender_running(config)
    enabled: bool | None = None
    skipped_reason: str | None = None
    if not enable:
        skipped_reason = "disabled_by_flag"
        next_step = NEXT_STEP_MANUAL
    elif running:
        skipped_reason = "blender_running"
        next_step = NEXT_STEP_RUNNING
    else:
        _enable_via_blender(config, addons_dir)
        enabled = True
        next_step = NEXT_STEP_ENABLED

    return {
        "ok": True,
        "runtime": config.runtime_label(),
        "addon_module": ADDON_MODULE,
        "addons_dir": str(addons_dir),
        "addon_dir": str(dest),
        "addon_files_written": 0 if same else len(sources),
        "addon_already_current": same,
        "backup_path": str(backup_path) if backup_path else None,
        "token_file": str(config.live_token_path),
        "token_file_mode": "600",
        "enabled": enabled,
        "enable_skipped_reason": skipped_reason,
        "blender_was_running": running,
        "next_step": next_step,
    }
