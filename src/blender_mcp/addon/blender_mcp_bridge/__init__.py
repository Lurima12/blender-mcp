"""Blender MCP Bridge add-on: starts a loopback JSON-line bridge inside the open Blender GUI."""

from __future__ import annotations

bl_info = {
    "name": "Blender MCP Bridge",
    "author": "Lurima12",
    "version": (0, 1, 0),
    "blender": (5, 3, 0),
    "location": "Edit > Preferences > Add-ons",
    "description": "Local bridge that lets the blender-mcp server control the open Blender session.",
    "category": "Interface",
}

import json
import os
import time

import bpy

_server = None
_actions = None
_info_path = ""
_legacy_info_path = ""
_config_dir_path = ""


def _resolve_config_dir() -> str:
    override = os.environ.get("BLENDER_MCP_CONFIG_DIR", "").strip()
    if override:
        return override
    return os.path.join(os.path.expanduser("~"), ".config", "blender-mcp")


def _poll():
    server = _server
    if server is None or not server.running:
        return None
    try:
        server.process_pending_once(block=False)
    except Exception as exc:  # never let the timer die silently
        print(f"Blender MCP Bridge: poll error: {type(exc).__name__}: {exc}", flush=True)
    return 0.05


def _safe_filepath() -> str:
    # During add-on registration at startup bpy.data can be a restricted object.
    try:
        return bpy.data.filepath or ""
    except Exception:
        return ""


def _remove_own_discovery(path: str) -> None:
    if not path or not os.path.isfile(path):
        return
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        if int(data.get("pid", -1)) == os.getpid():
            os.unlink(path)
    except (OSError, ValueError, TypeError):
        pass


def _remove_own_info() -> None:
    _remove_own_discovery(_info_path)
    _remove_own_discovery(_legacy_info_path)


def register() -> None:
    global _server, _actions, _info_path, _legacy_info_path, _config_dir_path
    from .actions import BlenderActions
    from .server import SERVICE_NAME, BridgeServer, write_json_atomic

    _config_dir_path = _resolve_config_dir()
    token_path = os.path.join(_config_dir_path, "live.token")
    _legacy_info_path = os.path.join(_config_dir_path, "live.json")
    _info_path = os.path.join(_config_dir_path, f"live-{os.getpid()}.json")
    if not os.path.isfile(token_path):
        print(
            f"Blender MCP Bridge: {token_path} is missing. Run `blender-mcp install-bridge` once, then restart Blender.",
            flush=True,
        )
        return
    try:
        with open(token_path, encoding="utf-8") as handle:
            token = handle.read().strip()
    except OSError as exc:
        print(f"Blender MCP Bridge: cannot read live token: {exc}", flush=True)
        return
    if not token:
        print("Blender MCP Bridge: live token is empty; bridge not started.", flush=True)
        return
    try:
        _actions = BlenderActions(mode="live")
        _server = BridgeServer(_actions, mode="live", allow_shutdown=False)
        port = _server.start(0, token)
    except Exception as exc:
        print(f"Blender MCP Bridge: could not start listener: {type(exc).__name__}: {exc}", flush=True)
        _server = None
        return
    info = {
        "service": SERVICE_NAME,
        "mode": "live",
        "port": int(port),
        "pid": os.getpid(),
        "filepath": _safe_filepath(),
        "blender_version": bpy.app.version_string,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    if not write_json_atomic(_info_path, info):
        print(f"Blender MCP Bridge: could not write {_info_path}", flush=True)
        _server.stop()
        _server = None
        return
    # Legacy single-file discovery for older servers; new servers read live-<pid>.json files.
    write_json_atomic(_legacy_info_path, info)
    if not bpy.app.timers.is_registered(_poll):
        # persistent=True keeps the timer alive when file.open loads another .blend.
        bpy.app.timers.register(_poll, first_interval=0.05, persistent=True)
    print(f"Blender MCP Bridge: live bridge listening on 127.0.0.1:{int(port)}", flush=True)


def unregister() -> None:
    global _server, _actions
    try:
        if bpy.app.timers.is_registered(_poll):
            bpy.app.timers.unregister(_poll)
    except Exception:
        pass
    if _server is not None:
        try:
            _server.stop()
        except Exception:
            pass
    _server = None
    _actions = None
    _remove_own_info()
