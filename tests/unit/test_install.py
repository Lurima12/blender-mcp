from __future__ import annotations

import stat

from blender_mcp.config import Config
from blender_mcp.install import install_bridge


def test_install_bridge_files_idempotent_backup_and_secrets(tmp_path):
    addons = tmp_path / "addons"
    cfg = Config(config_dir=tmp_path / "cfg", addons_dir=addons, cmd_override="blender")
    first = install_bridge(cfg, enable=False)
    assert first["ok"] is True
    assert first["enabled"] is None and first["enable_skipped_reason"] == "disabled_by_flag"
    assert first["addon_files_written"] == 3 and first["backup_path"] is None
    assert (addons / "blender_mcp_bridge" / "__init__.py").exists()
    assert (addons / "blender_mcp_bridge" / "server.py").exists()
    assert (addons / "blender_mcp_bridge" / "actions.py").exists()
    token_path = cfg.live_token_path
    token = token_path.read_text().strip()
    assert len(token) == 64 and stat.S_IMODE(token_path.stat().st_mode) == 0o600

    for path in addons.rglob("*"):
        if path.is_file():
            assert token not in path.read_text(errors="replace")
    for path in cfg.runtime_dir.rglob("*"):
        if path.is_file():
            assert token not in path.read_text(errors="replace")
    assert "bl_info" in (addons / "blender_mcp_bridge" / "__init__.py").read_text()

    second = install_bridge(cfg, enable=False)
    assert second["addon_already_current"] is True
    assert second["addon_files_written"] == 0 and second["backup_path"] is None

    init_py = addons / "blender_mcp_bridge" / "__init__.py"
    init_py.write_text("# local edit\n", encoding="utf-8")
    third = install_bridge(cfg, enable=False)
    assert third["addon_already_current"] is False and third["backup_path"] is not None
    backups = list((tmp_path / "cfg" / "backups").rglob("__init__.py"))
    assert backups and backups[0].read_text(encoding="utf-8") == "# local edit\n"
    assert "bl_info" in init_py.read_text(encoding="utf-8")
