"""Background Blender worker for live render/export.

Runs as: blender -b <snapshot.blend> --python-exit-code 1 --python worker_main.py -- <job.json>
The job file names an action (`render.image` or `export.scene`), its params, and a result path.
"""

from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bpy  # noqa: E402
from blender_mcp_bridge.actions import BlenderActions  # noqa: E402
from blender_mcp_bridge.server import write_json_atomic  # noqa: E402


def _select_objects(names: list[str]) -> None:
    for obj in bpy.context.view_layer.objects:
        obj.select_set(False)
    for name in names:
        obj = bpy.context.scene.objects.get(name)
        if obj is not None:
            obj.select_set(True)
            bpy.context.view_layer.objects.active = obj


def main() -> int:
    args = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    if not args:
        print("blender-mcp worker: missing job file", flush=True)
        return 2
    job_path = args[0]
    try:
        with open(job_path, encoding="utf-8") as handle:
            job = json.load(handle)
    except (OSError, ValueError) as exc:
        print(f"blender-mcp worker: could not read job file: {exc}", flush=True)
        return 2
    action = str(job.get("action", ""))
    params = job.get("params") if isinstance(job.get("params"), dict) else {}
    try:
        if action == "export.scene" and params.get("selected_only"):
            _select_objects([str(name) for name in job.get("selected_objects") or []])
        actions = BlenderActions(mode="worker")
        result = actions.dispatch(action, params)
    except Exception as exc:  # keep worker failures machine-readable
        result = {"ok": False, "error": {"code": "worker_error", "message": f"{type(exc).__name__}: {exc}"}}
    result_path = job.get("result_path")
    if isinstance(result_path, str) and result_path:
        write_json_atomic(result_path, result)
    if result.get("ok", False):
        print("BLENDER_MCP_WORKER_OK", flush=True)
        return 0
    error = result.get("error") or {}
    print(f"BLENDER_MCP_WORKER_ERROR {error.get('code', 'error')}: {error.get('message', 'unknown')}", flush=True)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
