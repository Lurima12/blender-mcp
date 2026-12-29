from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from blender_mcp import config as config_module
from blender_mcp.blender_paths import parse_paths_output, resolve_addons_dir
from blender_mcp.config import Config
from blender_mcp.errors import BlenderMcpError
from blender_mcp.files import atomic_write_text, ensure_token, read_token
from blender_mcp.paths import (
    resolve_blend_file,
    resolve_export_output,
    resolve_render_output,
    resolve_save_path,
    truncate_output,
)


def _clear_env(monkeypatch):
    for key in list(os.environ):
        if key.startswith("BLENDER_MCP_") or key in ("BLENDER_USER_CONFIG", "BLENDER_USER_SCRIPTS", "BLENDER_USER_EXTENSIONS"):
            monkeypatch.delenv(key, raising=False)


def test_config_env_command_and_paths(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("BLENDER_MCP_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setattr(config_module, "flatpak_app_installed", lambda app: True)
    monkeypatch.setattr(config_module, "find_native_blender", lambda: "/usr/bin/blender")
    cfg = Config.from_env()
    assert cfg.backend == "auto" and cfg.flatpak_app == "org.blender.Blender"
    assert cfg.live_token_path == tmp_path / "cfg" / "live.token"
    assert cfg.http_token_path == tmp_path / "cfg" / "http.token"
    assert cfg.addons_dir is None  # detected from the selected Blender at install/doctor time
    cmd, env = cfg.build_command(["--version"], extra_env={"BLENDER_MCP_CONFIG_DIR": str(tmp_path / "cfg")})
    assert cmd[:3] == ["flatpak", "run", f"--env=BLENDER_MCP_CONFIG_DIR={tmp_path / 'cfg'}"]
    assert cmd[3:6] == ["--command=blender", "org.blender.Blender", "--version"]
    assert env["BLENDER_MCP_CONFIG_DIR"] == str(tmp_path / "cfg")


def test_config_custom_command_overrides_and_validation(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("BLENDER_MCP_BLENDER_CMD", "/opt/blender --quiet")
    monkeypatch.setenv("BLENDER_MCP_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("BLENDER_MCP_ADDONS_DIR", str(tmp_path / "addons"))
    monkeypatch.setenv("BLENDER_USER_CONFIG", str(tmp_path / "userconf"))
    cfg = Config.from_env()
    assert cfg.addons_dir == tmp_path / "addons"
    assert dict(cfg.user_env) == {"BLENDER_USER_CONFIG": str(tmp_path / "userconf")}
    cmd, env = cfg.build_command(["-b"], extra_env=cfg.bridge_extra_env())
    assert cmd == ["/opt/blender", "--quiet", "-b"]
    assert env["BLENDER_MCP_CONFIG_DIR"] == str(tmp_path / "cfg")
    assert env["BLENDER_USER_CONFIG"] == str(tmp_path / "userconf")

    monkeypatch.setenv("BLENDER_MCP_BACKEND", "bogus")
    with pytest.raises(BlenderMcpError) as excinfo:
        Config.from_env()
    assert excinfo.value.code == "invalid_config"
    monkeypatch.setenv("BLENDER_MCP_BACKEND", "auto")
    monkeypatch.setenv("BLENDER_MCP_TIMEOUT", "0")
    with pytest.raises(BlenderMcpError) as excinfo:
        Config.from_env()
    assert excinfo.value.code == "invalid_config"


def test_tokens_are_private_and_stable(tmp_path):
    token_path = tmp_path / "cfg" / "live.token"
    token = ensure_token(token_path)
    assert len(token) == 64
    assert stat.S_IMODE(token_path.stat().st_mode) == 0o600
    assert ensure_token(token_path) == token
    os.chmod(token_path, 0o644)
    assert read_token(token_path) == token
    assert stat.S_IMODE(token_path.stat().st_mode) == 0o600
    atomic_write_text(tmp_path / "x.txt", "hello", mode=0o600)
    assert stat.S_IMODE((tmp_path / "x.txt").stat().st_mode) == 0o600


def test_path_resolution_rules(tmp_path):
    cfg = Config(config_dir=tmp_path / "cfg", cmd_override="blender")
    home_dir = tmp_path / "home"
    home_dir.mkdir()
    blend = home_dir / "scene.blend"
    blend.write_bytes(b"BLENDER")
    assert resolve_blend_file(str(blend), cfg) == blend.resolve()
    with pytest.raises(BlenderMcpError) as excinfo:
        resolve_blend_file(str(home_dir / "missing.blend"), cfg)
    assert excinfo.value.code == "file_not_found"
    with pytest.raises(BlenderMcpError) as excinfo:
        resolve_blend_file(str(home_dir / "scene.txt"), cfg)
    assert excinfo.value.code == "invalid_path"

    # relative outputs require a saved .blend path
    with pytest.raises(BlenderMcpError) as excinfo:
        resolve_render_output("renders/frame.png", None, cfg)
    assert excinfo.value.code == "relative_path_requires_saved_file"
    assert resolve_render_output("renders/frame", str(blend), cfg) == (home_dir / "renders" / "frame.png").resolve()
    with pytest.raises(BlenderMcpError) as excinfo:
        resolve_render_output("frame.jpg", str(blend), cfg)
    assert excinfo.value.code == "invalid_path"

    assert resolve_save_path("saved", str(blend), cfg) == (home_dir / "saved.blend").resolve()
    assert resolve_save_path("saved", None, cfg) == (Path.home() / "saved.blend").resolve()
    with pytest.raises(BlenderMcpError):
        resolve_save_path("saved.txt", str(blend), cfg)

    for fmt, ext in {"glb": ".glb", "gltf": ".gltf", "fbx": ".fbx", "obj": ".obj", "stl": ".stl"}.items():
        target = resolve_export_output(f"exports/out_{fmt}", str(blend), cfg, fmt)
        assert target.name == f"out_{fmt}{ext}"
    with pytest.raises(BlenderMcpError) as excinfo:
        resolve_export_output("exports/out.glb", str(blend), cfg, "obj")
    assert excinfo.value.code == "invalid_path"
    with pytest.raises(BlenderMcpError) as excinfo:
        resolve_export_output("out.glb", str(blend), cfg, "usd")
    assert excinfo.value.code == "invalid_format"


def test_runtime_selection_and_dynamic_addons_dir(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("BLENDER_MCP_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setattr(config_module, "flatpak_app_installed", lambda app: True)
    monkeypatch.setattr(config_module, "find_native_blender", lambda: "/usr/bin/blender")
    cfg = Config.from_env()
    assert cfg.runtime_choice.kind == "flatpak" and cfg.uses_flatpak() is True

    # auto falls back to a native `blender` on PATH when Flatpak is absent
    monkeypatch.setattr(config_module, "flatpak_app_installed", lambda app: False)
    native = Config.from_env()
    assert native.runtime_choice.kind == "native" and native.runtime_choice.prefix == ("/usr/bin/blender",)
    assert native.uses_flatpak() is False
    cmd, env = native.build_command(["--version"], extra_env={"BLENDER_MCP_CONFIG_DIR": str(tmp_path / "cfg")})
    assert cmd == ["/usr/bin/blender", "--version"]
    assert env["BLENDER_MCP_CONFIG_DIR"] == str(tmp_path / "cfg")

    # explicit native ignores Flatpak; explicit flatpak never silently falls back; custom command wins
    monkeypatch.setenv("BLENDER_MCP_RUNTIME", "native")
    monkeypatch.setattr(config_module, "flatpak_app_installed", lambda app: True)
    assert Config.from_env().runtime_choice.kind == "native"
    monkeypatch.setenv("BLENDER_MCP_RUNTIME", "flatpak")
    monkeypatch.setattr(config_module, "flatpak_app_installed", lambda app: False)
    with pytest.raises(BlenderMcpError) as excinfo:
        _ = Config.from_env().runtime_choice
    assert excinfo.value.code == "app_not_found"
    custom = Config(cmd_override="/opt/blender --quiet", runtime="flatpak")
    assert custom.runtime_choice.kind == "custom" and custom.uses_flatpak() is False
    assert custom.build_command(["-b"])[0][:3] == ["/opt/blender", "--quiet", "-b"]

    # no Flatpak and no native binary -> actionable error
    monkeypatch.setenv("BLENDER_MCP_RUNTIME", "auto")
    monkeypatch.setattr(config_module, "find_native_blender", lambda: None)
    with pytest.raises(BlenderMcpError) as excinfo:
        _ = Config().runtime_choice
    assert excinfo.value.code == "app_not_found" and "BLENDER_MCP_BLENDER_CMD" in (excinfo.value.hint or "")

    # path parser and explicit addons dir
    payload = '{"scripts_dir": "/home/u/.config/blender/5.3/scripts", "blender_version": "5.3.0", "version": [5, 3, 0]}'
    output = f"noise\nBLENDER_MCP_PATHS={payload}\n"
    parsed = parse_paths_output(output)
    assert parsed["addons_dir"] == "/home/u/.config/blender/5.3/scripts/addons"
    assert parsed["blender_version"] == "5.3.0"
    assert parse_paths_output("nothing useful") is None
    explicit = Config(config_dir=tmp_path / "cfg", cmd_override="blender", addons_dir=tmp_path / "addons")
    assert resolve_addons_dir(explicit) == tmp_path / "addons"


def test_flatpak_visibility_guard(tmp_path):
    cfg = Config(config_dir=tmp_path / "cfg", runtime="flatpak")  # Flatpak path guard active
    with pytest.raises(BlenderMcpError) as excinfo:
        resolve_render_output("/var/tmp/blender-mcp-out.png", "/home/nobody/scene.blend", cfg)
    assert excinfo.value.code == "path_not_visible_to_flatpak"
    assert resolve_render_output("/var/tmp/blender-mcp-out.png", None, Config(cmd_override="blender")).name == "blender-mcp-out.png"


def test_truncate_output():
    text = "a" * 50 + "b" * 20
    out = truncate_output(text, 20)
    assert out.endswith("b" * 20) and "truncated 50 chars" in out
