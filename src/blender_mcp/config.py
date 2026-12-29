"""Environment-driven configuration for blender-mcp."""

from __future__ import annotations

import os
import shlex
from dataclasses import dataclass, field
from pathlib import Path

from .errors import BlenderMcpError

SERVICE_NAME = "blender-mcp"
DEFAULT_FLATPAK_APP = "org.blender.Blender"
DEFAULT_TIMEOUT = 30.0
DEFAULT_ADDONS_SUBDIR = Path("config/blender/5.3/scripts/addons")
BACKENDS = ("auto", "live", "headless")
PASSTHROUGH_ENV = ("BLENDER_USER_CONFIG", "BLENDER_USER_SCRIPTS", "BLENDER_USER_EXTENSIONS")


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise BlenderMcpError("invalid_config", f"{name} must be a number, got {raw!r}") from exc
    if value <= 0:
        raise BlenderMcpError("invalid_config", f"{name} must be greater than zero")
    return value


def default_addons_dir() -> Path:
    return Path.home() / ".var/app/org.blender.Blender" / DEFAULT_ADDONS_SUBDIR


@dataclass(frozen=True)
class Config:
    backend: str = "auto"
    file: str | None = None
    flatpak_app: str = DEFAULT_FLATPAK_APP
    cmd_override: str | None = None
    timeout: float = DEFAULT_TIMEOUT
    config_dir: Path = field(default_factory=lambda: Path("~/.config/blender-mcp").expanduser())
    addons_dir: Path = field(default_factory=default_addons_dir)
    user_env: tuple[tuple[str, str], ...] = ()

    @classmethod
    def from_env(cls) -> Config:
        backend = os.environ.get("BLENDER_MCP_BACKEND", "auto").strip().lower() or "auto"
        if backend not in BACKENDS:
            raise BlenderMcpError(
                "invalid_config",
                f"BLENDER_MCP_BACKEND must be one of {', '.join(BACKENDS)}; got {backend!r}",
            )
        raw_dir = os.environ.get("BLENDER_MCP_CONFIG_DIR", "").strip()
        config_dir = Path(raw_dir).expanduser() if raw_dir else Path("~/.config/blender-mcp").expanduser()
        raw_addons = os.environ.get("BLENDER_MCP_ADDONS_DIR", "").strip()
        addons_dir = Path(raw_addons).expanduser() if raw_addons else default_addons_dir()
        user_env = tuple((key, os.environ[key]) for key in PASSTHROUGH_ENV if os.environ.get(key))
        return cls(
            backend=backend,
            file=os.environ.get("BLENDER_MCP_FILE", "").strip() or None,
            flatpak_app=os.environ.get("BLENDER_MCP_FLATPAK_APP", DEFAULT_FLATPAK_APP).strip() or DEFAULT_FLATPAK_APP,
            cmd_override=os.environ.get("BLENDER_MCP_BLENDER_CMD", "").strip() or None,
            timeout=_env_float("BLENDER_MCP_TIMEOUT", DEFAULT_TIMEOUT),
            config_dir=config_dir,
            addons_dir=addons_dir,
            user_env=user_env,
        )

    # --- paths -------------------------------------------------------------------------
    @property
    def live_token_path(self) -> Path:
        return self.config_dir / "live.token"

    @property
    def live_info_path(self) -> Path:
        return self.config_dir / "live.json"

    @property
    def headless_token_path(self) -> Path:
        return self.config_dir / "headless.token"

    @property
    def headless_port_path(self) -> Path:
        return self.config_dir / "headless.port"

    @property
    def headless_ready_path(self) -> Path:
        return self.config_dir / "headless.ready"

    @property
    def runtime_dir(self) -> Path:
        return self.config_dir / "runtime"

    @property
    def http_token_path(self) -> Path:
        return self.config_dir / "http.token"

    @property
    def backups_dir(self) -> Path:
        return self.config_dir / "backups"

    @property
    def headless_log_path(self) -> Path:
        return self.config_dir / "headless.log"

    @property
    def addon_dir(self) -> Path:
        return self.addons_dir / "blender_mcp_bridge"

    # --- processes ---------------------------------------------------------------------
    def build_command(self, args: list[str], *, extra_env: dict[str, str] | None = None) -> tuple[list[str], dict[str, str]]:
        """Return (argv, env) for launching Blender with `args`."""
        env = dict(os.environ)
        env.update(extra_env or {})
        if self.cmd_override:
            return shlex.split(self.cmd_override) + list(args), env
        cmd = ["flatpak", "run"]
        for key, value in (extra_env or {}).items():
            cmd.append(f"--env={key}={value}")
        cmd += ["--command=blender", self.flatpak_app, *args]
        return cmd, env

    def bridge_extra_env(self) -> dict[str, str]:
        """Environment the bridges need to find the same config directory (and test overrides)."""
        env = {"BLENDER_MCP_CONFIG_DIR": str(self.config_dir)}
        env.update(dict(self.user_env))
        return env
