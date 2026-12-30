from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import pytest

from blender_mcp import operations
from blender_mcp.backends import BackendManager
from blender_mcp.bridge import probe_live
from blender_mcp.config import Config
from blender_mcp.errors import BlenderMcpError
from blender_mcp.install import install_bridge

pytestmark = pytest.mark.integration

APP_ID = "org.blender.Blender"


def _app_available() -> bool:
    if shutil.which("flatpak") is None:
        return False
    proc = subprocess.run(["flatpak", "info", APP_ID], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return proc.returncode == 0


requires_app = pytest.mark.skipif(not _app_available(), reason="Flatpak Blender 5.3 is not installed")


@pytest.fixture
def home_tmp():
    base = Path.home() / ".cache" / "blender-mcp-tests"
    base.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="run-", dir=base))
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def manager(home_tmp):
    cfg = Config(backend="auto", config_dir=home_tmp / "config", timeout=30)
    mgr = BackendManager(cfg)
    yield mgr
    mgr.close()
    time.sleep(0.4)  # let Flatpak reap the headless process before the next test checks for running Blender


def _png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()[:24]
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def _stop_process(proc: subprocess.Popen):
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError, OSError):
            proc.terminate()
        try:
            proc.wait(timeout=6)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                proc.kill()
            proc.wait(timeout=5)


@requires_app
def test_dynamic_addon_path_detection(home_tmp):
    from blender_mcp.blender_paths import detect_blender_paths, resolve_addons_dir
    from blender_mcp.config import Config

    # Explicit config dir + no addons override: asks the selected Blender for its real scripts dir and caches it.
    cfg = Config(backend="auto", config_dir=home_tmp / "detect-config", timeout=30)
    detected = detect_blender_paths(cfg)
    assert detected["source"] == "detected", detected
    assert detected["addons_dir"].endswith("/scripts/addons")
    assert Path(detected["addons_dir"]).is_absolute() and "blender" in detected["addons_dir"]
    assert cfg.paths_cache_path.exists()
    resolved = resolve_addons_dir(cfg)
    assert str(resolved) == detected["addons_dir"]


@requires_app
def test_headless_full_workflow(manager, home_tmp):
    state = operations.get_state(manager, "auto")
    assert state["backend"] == "headless" and state["live_available"] is False
    assert state["blender_version"].startswith("5.3")
    assert state["headless_start_seconds"] <= 25
    assert manager.headless_pid() is not None

    created = operations.create_scene(manager, "Main", "headless")
    assert created["name"] == "Main" and created["active"] == "Main" and created["object_count"] == 0
    scenes = operations.list_scenes(manager, "headless")
    assert scenes["active"] == "Main" and {s["name"] for s in scenes["scenes"]} >= {"Main", "Scene"}

    box = operations.add_object(
        manager,
        {"object_type": "MESH", "primitive": "cube", "name": "Box", "location": [0, 0, 1]},
        "headless",
    )
    assert box["type"] == "MESH" and box["mesh"]["vertices"] == 8 and box["mesh"]["polygons"] == 6
    assert box["dimensions"] == [2.0, 2.0, 2.0]
    ball = operations.add_object(
        manager, {"object_type": "MESH", "primitive": "uv_sphere", "name": "Ball", "location": [3, 0, 1]}, "headless"
    )
    assert ball["type"] == "MESH"
    cam = operations.add_object(
        manager,
        {"object_type": "CAMERA", "name": "Cam", "location": [0, -6, 2], "rotation_degrees": [70, 0, 0]},
        "headless",
    )
    assert cam["type"] == "CAMERA" and cam["camera"]["lens"] == 50.0
    light = operations.add_object(
        manager,
        {"object_type": "LIGHT", "name": "Key", "light_type": "POINT", "location": [2, -2, 3], "energy": 1000},
        "headless",
    )
    assert light["type"] == "LIGHT" and light["light"]["energy"] == 1000.0
    marker = operations.add_object(manager, {"object_type": "EMPTY", "name": "Marker", "location": [0, 0, 0]}, "headless")
    assert marker["type"] == "EMPTY"

    with pytest.raises(BlenderMcpError) as excinfo:
        operations.add_object(manager, {"object_type": "MESH", "primitive": "teapot", "name": "Nope"}, "headless")
    assert excinfo.value.code == "invalid_primitive"
    with pytest.raises(BlenderMcpError) as excinfo:
        operations.add_object(manager, {"object_type": "EMPTY", "name": "Box"}, "headless")
    assert excinfo.value.code == "object_exists"

    updated = operations.update_object(
        manager,
        {"name": "Box", "location": [0, 0, 2], "scale": [1.5, 1.5, 1.5]},
        "headless",
    )
    assert updated["location"] == [0.0, 0.0, 2.0] and updated["scale"] == [1.5, 1.5, 1.5]
    assert updated["dimensions"] == [3.0, 3.0, 3.0]
    cam2 = operations.update_object(manager, {"name": "Cam", "lens": 35}, "headless")
    assert cam2["camera"]["lens"] == 35.0
    light2 = operations.update_object(manager, {"name": "Key", "energy": 800, "light_color": [1.0, 0.9, 0.8]}, "headless")
    assert light2["light"]["energy"] == 800.0 and light2["light"]["color"] == [1.0, 0.9, 0.8]
    with pytest.raises(BlenderMcpError) as excinfo:
        operations.update_object(manager, {"name": "Box", "location": [9, 9, 9], "lens": 10}, "headless")
    assert excinfo.value.code == "not_a_camera"
    assert operations.get_object(manager, "Box", "headless")["location"] == [0.0, 0.0, 2.0]

    material = operations.create_material(
        manager,
        {"name": "RedMat", "base_color": [0.8, 0.1, 0.1, 1.0], "metallic": 0.2, "roughness": 0.3},
        "headless",
    )
    assert material["name"] == "RedMat" and material["base_color"] == [0.8, 0.1, 0.1, 1.0]
    assert material["metallic"] == 0.2 and material["roughness"] == 0.3
    with pytest.raises(BlenderMcpError) as excinfo:
        operations.create_material(manager, {"name": "RedMat"}, "headless")
    assert excinfo.value.code == "material_exists"
    with pytest.raises(BlenderMcpError) as excinfo:
        operations.create_material(manager, {"name": "Bad", "roughness": 2.0}, "headless")
    assert excinfo.value.code == "invalid_params"
    assigned = operations.assign_material(manager, "Box", "RedMat", "headless")
    assert assigned == {"object": "Box", "material": "RedMat", "slot": 0, "backend": "headless"}
    box_detail = operations.get_object(manager, "Box", "headless")
    assert box_detail["materials"] == ["RedMat"] and box_detail["mesh"]["material_slots"] == 1
    mats = operations.list_materials(manager, "headless")
    red = next(m for m in mats["materials"] if m["name"] == "RedMat")
    assert red["roughness"] == 0.3 and red["metallic"] == 0.2

    py_expr = operations.execute_python(manager, "len([o for o in C.scene.objects if o.type == 'MESH'])", 30, "headless")
    assert py_expr["result"] == 2 and py_expr["backend"] == "headless"
    py_exec = operations.execute_python(
        manager,
        'print("PY_OK")\nresult = {"scene": C.scene.name, "vec": Vector((1, 2, 3)), "names": [o.name for o in C.scene.objects]}',
        30,
        "headless",
    )
    assert py_exec["result"]["scene"] == "Main" and py_exec["result"]["vec"] == [1.0, 2.0, 3.0]
    assert set(py_exec["result"]["names"]) == {"Box", "Ball", "Cam", "Key", "Marker"}
    assert "PY_OK" in py_exec["stdout"]
    with pytest.raises(BlenderMcpError) as excinfo:
        operations.execute_python(manager, "raise ValueError('bad thing')", 30, "headless")
    assert excinfo.value.code == "python_runtime_error" and "bad thing" in excinfo.value.message

    # Relative output needs a saved .blend file.
    with pytest.raises(BlenderMcpError) as excinfo:
        operations.render_image(
            manager,
            output_path="renders/frame.png",
            camera="Cam",
            engine="CYCLES",
            resolution_x=160,
            resolution_y=120,
            samples=4,
            timeout_seconds=60,
            backend="headless",
        )
    assert excinfo.value.code == "relative_path_requires_saved_file"

    saved = operations.save_file(manager, str(home_tmp / "test.blend"), "headless")
    assert Path(saved["filepath"]) == (home_tmp / "test.blend").resolve()
    assert saved["dirty"] is False and saved["size_bytes"] > 0
    state_saved = operations.get_state(manager, "headless")
    assert state_saved["filepath"] == str((home_tmp / "test.blend").resolve()) and state_saved["dirty"] is False

    # B-4: read_only Python does not mark the saved session dirty; default Python still does.
    ro = operations.execute_python(manager, "len(C.scene.objects)", 30, "headless", read_only=True)
    assert ro["result"] == 5 and ro["read_only"] is True
    assert operations.get_state(manager, "headless")["dirty"] is False
    operations.execute_python(manager, "result = len(C.scene.objects)", 30, "headless")
    assert operations.get_state(manager, "headless")["dirty"] is True

    rendered = operations.render_image(
        manager,
        output_path="renders/frame.png",
        camera="Cam",
        engine="CYCLES",
        resolution_x=160,
        resolution_y=120,
        samples=4,
        timeout_seconds=60,
        backend="headless",
    )
    assert rendered["backend"] == "headless" and rendered["engine"] == "CYCLES"
    output = Path(rendered["output_path"])
    assert output == (home_tmp / "renders" / "frame.png").resolve()
    assert (rendered["width"], rendered["height"]) == (160, 120) and _png_size(output) == (160, 120)
    assert output.stat().st_size > 500
    with pytest.raises(BlenderMcpError) as excinfo:
        operations.render_image(
            manager,
            output_path="renders/frame.png",
            camera="Box",
            engine=None,
            resolution_x=None,
            resolution_y=None,
            samples=None,
            timeout_seconds=30,
            backend="headless",
        )
    assert excinfo.value.code == "not_a_camera"

    exports = {}
    for fmt, ext in {"glb": ".glb", "gltf": ".gltf", "fbx": ".fbx", "obj": ".obj", "stl": ".stl"}.items():
        result = operations.export_scene(
            manager,
            filepath=f"exports/scene_{fmt}",
            fmt=fmt,
            selected_only=False,
            apply_modifiers=True,
            timeout_seconds=60,
            backend="headless",
        )
        path = Path(result["filepath"])
        assert path == (home_tmp / "exports" / f"scene_{fmt}{ext}").resolve()
        assert path.exists() and path.stat().st_size > 100 and result["format"] == fmt
        exports[fmt] = result
    assert (home_tmp / "exports" / "scene_gltf.bin").exists()

    # Unsaved-changes guard: save a copy, make an unsaved change, then try opening the original file.
    copy = operations.save_file(manager, str(home_tmp / "copy.blend"), "headless")
    assert Path(copy["filepath"]).name == "copy.blend"
    operations.create_material(manager, {"name": "DirtyMat"}, "headless")
    assert operations.get_state(manager, "headless")["dirty"] is True
    with pytest.raises(BlenderMcpError) as excinfo:
        manager.open_file(str(home_tmp / "test.blend"), "headless", discard_unsaved=False)
    assert excinfo.value.code == "unsaved_changes"
    opened = manager.open_file(str(home_tmp / "test.blend"), "headless", discard_unsaved=True)
    assert opened.mode == "headless"
    after_open = operations.get_state(manager, "headless")
    assert after_open["filepath"] == str((home_tmp / "test.blend").resolve()) and after_open["dirty"] is False
    assert after_open["scene"] == "Main"
    assert "DirtyMat" not in {m["name"] for m in operations.list_materials(manager, "headless")["materials"]}
    names = {o["name"] for o in operations.list_objects(manager, None, "headless")["objects"]}
    assert names == {"Box", "Ball", "Cam", "Key", "Marker"}
    restored = operations.get_object(manager, "Box", "headless")
    assert restored["dimensions"] == [3.0, 3.0, 3.0] and restored["materials"] == ["RedMat"]

    deleted = operations.delete_object(manager, "Ball", "headless")
    assert deleted["deleted"] == "Ball" and deleted["data_removed"] is True
    with pytest.raises(BlenderMcpError) as excinfo:
        operations.get_object(manager, "Ball", "headless")
    assert excinfo.value.code == "object_not_found"

    alt = operations.create_scene(manager, "Alt", "headless")
    assert alt["active"] == "Alt" and alt["object_count"] == 0
    back = operations.set_scene(manager, "Main", "headless")
    assert back["active"] == "Main" and back["object_count"] == 4


@requires_app
def test_two_headless_sessions_share_one_config_dir(home_tmp):
    from blender_mcp.config import Config

    shared = Config(backend="headless", config_dir=home_tmp / "shared-config", timeout=30)
    first = BackendManager(shared)
    second = BackendManager(shared)
    try:
        assert operations.get_state(first, "headless")["backend"] == "headless"
        assert operations.get_state(second, "headless")["backend"] == "headless"
        ready_files = sorted(p.name for p in (home_tmp / "shared-config").glob("headless-*.ready"))
        assert len(ready_files) == 2 and all(name != "headless.ready" for name in ready_files)
        operations.create_scene(first, "SceneA", "headless")
        operations.create_scene(second, "SceneB", "headless")
        assert operations.get_state(first, "headless")["scene"] == "SceneA"
        assert operations.get_state(second, "headless")["scene"] == "SceneB"
        first.close()
        # Closing one session must not remove the other session's files or stop its backend.
        still = operations.get_state(second, "headless")
        assert still["scene"] == "SceneB"
        remaining = sorted(p.name for p in (home_tmp / "shared-config").glob("headless-*.ready"))
        assert len(remaining) == 1
    finally:
        first.close()
        second.close()


@requires_app
@pytest.mark.skipif(not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")), reason="no graphical display")
def test_live_gui_and_auto_fallback(home_tmp):
    cfg = Config(
        backend="auto",
        config_dir=home_tmp / "config",
        addons_dir=home_tmp / "blender-scripts" / "addons",
        user_env=(
            ("BLENDER_USER_CONFIG", str(home_tmp / "blender-config")),
            ("BLENDER_USER_SCRIPTS", str(home_tmp / "blender-scripts")),
        ),
        timeout=30,
    )
    for directory in (cfg.config_dir, cfg.addons_dir, home_tmp / "blender-config", home_tmp / "project"):
        directory.mkdir(parents=True, exist_ok=True)
    # If a previous headless instance is still leaving Flatpak's process list, wait briefly so installer can auto-enable.
    for _ in range(40):
        proc = subprocess.run(["flatpak", "ps", "--columns=application"], capture_output=True, text=True, check=False)
        if "org.blender.Blender" not in [line.strip() for line in proc.stdout.splitlines()]:
            break
        time.sleep(0.25)
    installed = install_bridge(cfg)
    assert installed["enabled"] is True and installed["enable_skipped_reason"] is None
    assert (cfg.addons_dir / "blender_mcp_bridge" / "__init__.py").exists()
    assert cfg.live_token_path.stat().st_mode & 0o077 == 0

    log_path = home_tmp / "blender-gui.log"
    log = open(log_path, "wb")
    cmd, env = cfg.build_command([], extra_env=cfg.bridge_extra_env())
    blender = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True)
    mgr = BackendManager(cfg)
    try:
        deadline = time.monotonic() + 75
        live = None
        while time.monotonic() < deadline:
            if blender.poll() is not None:
                raise AssertionError("Blender exited during startup: " + log_path.read_text(errors="replace")[-2000:])
            live = probe_live(cfg)
            if live is not None:
                break
            time.sleep(0.25)
        assert live is not None, "live bridge did not appear: " + log_path.read_text(errors="replace")[-2000:]

        state = operations.get_state(mgr, "auto")
        assert state["backend"] == "live" and state["live_available"] is True
        assert state["blender_version"].startswith("5.3")
        resolved = mgr.resolve("auto")
        assert resolved.mode == "live"

        scene = operations.create_scene(mgr, "LiveScene", "auto")
        assert scene["active"] == "LiveScene"

        # Live undo/redo (B-2): each typed mutation pushes an undo step; undo/redo via read_only Python.
        def live_undo_redo(operation: str) -> list[str]:
            result = operations.execute_python(
                mgr,
                f"C.scene  # keep context\nr = bpy.ops.ed.{operation}()\nresult = sorted(o.name for o in C.scene.objects)",
                30,
                "auto",
                read_only=True,
            )
            assert result["backend"] == "live" and result["read_only"] is True
            return result["result"]

        operations.add_object(mgr, {"object_type": "MESH", "primitive": "cube", "name": "UndoTemp"}, "auto")
        after_add_undo = live_undo_redo("undo")
        assert "UndoTemp" not in after_add_undo
        assert "UndoTemp" in live_undo_redo("redo")
        # Delete is undoable/redoable too.
        operations.delete_object(mgr, "UndoTemp", "auto")
        assert "UndoTemp" not in [o["name"] for o in operations.list_objects(mgr, None, "auto")["objects"]]
        assert "UndoTemp" in live_undo_redo("undo")
        assert "UndoTemp" not in live_undo_redo("redo")

        box = operations.add_object(mgr, {"object_type": "MESH", "primitive": "cube", "name": "LiveBox", "location": [0, 0, 1]}, "auto")
        assert box["type"] == "MESH" and box["backend"] == "live"
        # B-2: object.update is undoable/redoable.
        operations.update_object(mgr, {"name": "LiveBox", "location": [9, 9, 9]}, "auto")
        live_undo_redo("undo")
        assert operations.get_object(mgr, "LiveBox", "auto")["location"] == [0.0, 0.0, 1.0]
        live_undo_redo("redo")
        assert operations.get_object(mgr, "LiveBox", "auto")["location"] == [9.0, 9.0, 9.0]
        operations.add_object(
            mgr, {"object_type": "CAMERA", "name": "LiveCam", "location": [0, -6, 2], "rotation_degrees": [70, 0, 0]}, "auto"
        )
        operations.add_object(
            mgr, {"object_type": "LIGHT", "name": "LiveLight", "light_type": "POINT", "location": [2, -2, 3], "energy": 1000}, "auto"
        )
        mat = operations.create_material(mgr, {"name": "LiveMat", "base_color": [0.2, 0.5, 0.9, 1.0], "roughness": 0.4}, "auto")
        assert mat["backend"] == "live"
        # B-2: material create and assign are undoable/redoable.
        live_undo_redo("undo")
        assert "LiveMat" not in {m["name"] for m in operations.list_materials(mgr, "auto")["materials"]}
        live_undo_redo("redo")
        assert "LiveMat" in {m["name"] for m in operations.list_materials(mgr, "auto")["materials"]}
        operations.assign_material(mgr, "LiveBox", "LiveMat", "auto")
        live_undo_redo("undo")
        assert operations.get_object(mgr, "LiveBox", "auto")["materials"] == []
        live_undo_redo("redo")
        assert operations.get_object(mgr, "LiveBox", "auto")["materials"] == ["LiveMat"]
        updated = operations.update_object(mgr, {"name": "LiveBox", "location": [0, 0, 2], "scale": [1.25, 1.25, 1.25]}, "auto")
        assert updated["backend"] == "live" and updated["dimensions"] == [2.5, 2.5, 2.5]

        # Backup snapshots the in-memory (unsaved) live session into the backups folder.
        backup = operations.backup_file(mgr, "live-unsaved", "auto")
        backup_path = Path(backup["path"])
        assert backup["backend"] == "live" and backup_path.exists() and backup_path.stat().st_size > 1000
        assert backup_path == (cfg.config_dir / "backups" / "files").resolve() / backup_path.name
        assert backup_path.name.endswith("-live-unsaved.blend")
        executed = operations.execute_python(
            mgr,
            'result = {"scene": C.scene.name, "mode": "gui", "vec": Vector((4, 5, 6)), '
            '"mats": [m.name for m in C.object.data.materials]} if C.object else None',
            30,
            "auto",
        )
        assert executed["backend"] == "live" and executed["mode"] == "live"
        assert executed["result"]["vec"] == [4.0, 5.0, 6.0]

        project = home_tmp / "project"
        saved = operations.save_file(mgr, str(project / "live.blend"), "auto")
        assert saved["backend"] == "live" and Path(saved["filepath"]) == (project / "live.blend").resolve()
        assert saved["dirty"] is False and Path(saved["filepath"]).exists()

        # B-4 in live mode: read_only Python leaves the clean state untouched.
        ro_live = operations.execute_python(mgr, "len(C.scene.objects)", 30, "auto", read_only=True)
        assert ro_live["backend"] == "live" and ro_live["read_only"] is True
        assert operations.get_state(mgr, "auto")["dirty"] is False

        # B-6: a worker timeout is killed and cleaned up without leaving snapshot/job/result files or killing the bridge.
        with pytest.raises(BlenderMcpError) as excinfo:
            operations.render_image(
                mgr,
                output_path=str(project / "timeout.png"),
                camera="LiveCam",
                engine="CYCLES",
                resolution_x=160,
                resolution_y=120,
                samples=4,
                timeout_seconds=1,
                backend="auto",
            )
        assert excinfo.value.code == "render_timed_out"
        assert mgr.get_state("auto")["backend"] == "live"
        assert not list(project.glob(".*.mcp-snapshot-*.blend"))
        worker_dir = cfg.config_dir / "worker"
        leftovers = [p.name for p in worker_dir.glob("*")] if worker_dir.is_dir() else []
        assert leftovers == [], leftovers

        # Live render runs in a background worker. While it runs, the bridge must keep answering quickly.
        render_box: dict = {}

        def _do_render():
            try:
                render_box["value"] = operations.render_image(
                    mgr,
                    output_path=str(project / "live.png"),
                    camera="LiveCam",
                    engine="CYCLES",
                    resolution_x=160,
                    resolution_y=120,
                    samples=4,
                    timeout_seconds=90,
                    backend="auto",
                )
            except Exception as exc:  # surfaced in the main test thread
                render_box["error"] = exc

        worker_thread = threading.Thread(target=_do_render)
        worker_thread.start()
        latencies = []
        while worker_thread.is_alive():
            started = time.monotonic()
            during = operations.get_state(mgr, "auto")
            latencies.append(time.monotonic() - started)
            assert during["backend"] == "live"
            time.sleep(0.05)
        worker_thread.join()
        assert "error" not in render_box, render_box.get("error")
        rendered = render_box["value"]
        assert rendered["backend"] == "live" and rendered["engine"] == "CYCLES"
        assert rendered.get("background_worker") is True and rendered.get("execution") == "background_worker"
        assert latencies and max(latencies) < 1.0, f"bridge blocked during live render: {latencies}"
        assert _png_size(Path(rendered["output_path"])) == (160, 120)
        persisted = operations.execute_python(
            mgr,
            's = C.scene; result = {"engine": s.render.engine, "camera": s.camera.name, '
            '"x": s.render.resolution_x, "y": s.render.resolution_y}',
            30,
            "auto",
        )
        assert persisted["result"] == {"engine": "CYCLES", "camera": "LiveCam", "x": 160, "y": 120}
        exported = operations.export_scene(
            mgr,
            filepath=str(project / "live.glb"),
            fmt="glb",
            selected_only=False,
            apply_modifiers=True,
            timeout_seconds=60,
            backend="auto",
        )
        assert exported["backend"] == "live" and Path(exported["filepath"]).exists()
        assert exported.get("background_worker") is True and exported.get("execution") == "background_worker"

        # B-1: explicit synchronous fallback on the live main thread (no worker snapshot).
        sync_render = operations.render_image(
            mgr,
            output_path=str(project / "live-sync.png"),
            camera="LiveCam",
            engine="CYCLES",
            resolution_x=160,
            resolution_y=120,
            samples=4,
            timeout_seconds=60,
            backend="auto",
            execution="main_thread",
        )
        assert sync_render["backend"] == "live" and sync_render["execution"] == "main_thread"
        assert "background_worker" not in sync_render
        assert _png_size(Path(sync_render["output_path"])) == (160, 120)
        sync_export = operations.export_scene(
            mgr,
            filepath=str(project / "live-sync.glb"),
            fmt="glb",
            selected_only=False,
            apply_modifiers=True,
            timeout_seconds=60,
            backend="auto",
            execution="main_thread",
        )
        assert sync_export["backend"] == "live" and sync_export["execution"] == "main_thread"
        assert Path(sync_export["filepath"]).exists()

        # Save a copy, then reopen the original in the live GUI: the persistent timer must keep the bridge alive.
        copy = operations.save_file(mgr, str(project / "copy.blend"), "auto")
        assert Path(copy["filepath"]).name == "copy.blend" and copy["backend"] == "live"
        reopened = operations.open_file(mgr, str(project / "live.blend"), False, "auto")
        assert reopened["backend"] == "live" and reopened["opened"] is True
        assert Path(reopened["filepath"]) == (project / "live.blend").resolve()
        assert reopened["scene"] == "LiveScene" and reopened["dirty"] is False
        scene_objects = operations.list_objects(mgr, None, "auto")
        assert scene_objects["backend"] == "live"
        assert {o["name"] for o in scene_objects["objects"]} == {"LiveBox", "LiveCam", "LiveLight"}
        live_box = operations.get_object(mgr, "LiveBox", "auto")
        assert live_box["materials"] == ["LiveMat"] and live_box["dimensions"] == [2.5, 2.5, 2.5]
    finally:
        _stop_process(blender)
        log.close()
        mgr.close()  # also clean up if an assertion failed inside the live section
        time.sleep(0.4)

    try:
        with pytest.raises(BlenderMcpError) as excinfo:
            mgr.resolve("live")
        assert excinfo.value.code == "live_bridge_unavailable"
        fallback = mgr.get_state("auto")
        assert fallback["backend"] == "headless" and fallback["live_available"] is False
        # Headless fallback can open the same file that was saved in the live GUI.
        fallback_file = operations.open_file(mgr, str(project / "live.blend"), False, "headless")
        assert fallback_file["backend"] == "headless" and fallback_file["scene"] == "LiveScene"
        box = operations.get_object(mgr, "LiveBox", "headless")
        assert box["materials"] == ["LiveMat"] and box["dimensions"] == [2.5, 2.5, 2.5]
        assert {o["name"] for o in operations.list_objects(mgr, None, "headless")["objects"]} == {"LiveBox", "LiveCam", "LiveLight"}
        headless_backup = operations.backup_file(mgr, "headless", "headless")
        assert headless_backup["backend"] == "headless" and Path(headless_backup["path"]).exists()
        assert headless_backup["size_bytes"] > 1000
    finally:
        mgr.close()
