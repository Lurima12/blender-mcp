"""Headless entry: blender -b --factory-startup [file.blend] --python headless_main.py

Reads token/port files written by the MCP server, starts the loopback bridge,
writes a non-secret ready file, then pumps queued requests on the main thread.
"""

from __future__ import annotations

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bpy  # noqa: E402
from blender_mcp_bridge.actions import BlenderActions  # noqa: E402
from blender_mcp_bridge.server import SERVICE_NAME, BridgeServer, write_json_atomic  # noqa: E402


def _remove_own_ready(path: str) -> None:
    if not path or not os.path.isfile(path):
        return
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        if int(data.get("pid", -1)) == os.getpid():
            os.unlink(path)
    except (OSError, ValueError, TypeError):
        pass


def main() -> int:
    config_dir = os.environ.get("BLENDER_MCP_CONFIG_DIR", "").strip()
    if not config_dir:
        config_dir = os.path.join(os.path.expanduser("~"), ".config", "blender-mcp")
    session_id = os.environ.get("BLENDER_MCP_HEADLESS_ID", "").strip()
    prefix = "headless" if not session_id else f"headless-{session_id}"
    token_path = os.path.join(config_dir, f"{prefix}.token")
    port_path = os.path.join(config_dir, f"{prefix}.port")
    ready_path = os.path.join(config_dir, f"{prefix}.ready")
    try:
        with open(token_path, encoding="utf-8") as handle:
            token = handle.read().strip()
        with open(port_path, encoding="utf-8") as handle:
            port = int(handle.read().strip())
    except (OSError, ValueError) as exc:
        print(f"blender-mcp: missing or invalid headless token/port in {config_dir}: {exc}", flush=True)
        return 2
    if not token or port <= 0 or port > 65535:
        print(f"blender-mcp: invalid headless token/port in {config_dir}", flush=True)
        return 2
    actions = BlenderActions(mode="headless")
    server = BridgeServer(actions, mode="headless", allow_shutdown=True)
    try:
        bound_port = server.start(port, token)
    except OSError as exc:
        print(f"blender-mcp: could not listen on 127.0.0.1:{port}: {exc}", flush=True)
        return 3
    info = {
        "service": SERVICE_NAME,
        "mode": "headless",
        "port": int(bound_port),
        "pid": os.getpid(),
        "filepath": bpy.data.filepath or "",
        "blender_version": bpy.app.version_string,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    if not write_json_atomic(ready_path, info):
        print(f"blender-mcp: could not write ready file {ready_path}", flush=True)
        server.stop()
        return 4
    print(f"blender-mcp headless bridge ready on 127.0.0.1:{int(bound_port)}", flush=True)
    try:
        while server.running and not server.stop_event.is_set():
            server.process_pending_once(block=True, timeout=0.1)
    finally:
        server.stop()
        _remove_own_ready(ready_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
