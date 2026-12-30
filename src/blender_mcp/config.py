"""Environment-driven configuration for blender-mcp."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from .errors import BlenderMcpError

SERVICE_NAME = "blender-mcp"
DEFAULT_FLATPAK_APP = "org.blender.Blender"
DEFAULT_TIMEOUT = 30.0
BACKENDS = ("auto", "live", "headless")
RUNTIMES = ("auto", "flatpak", "native")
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


def flatpak_app_installed(app: str) -> bool:
    flatpak = shutil.which("flatpak")
    if not flatpak:
        return False
    try:
        proc = subprocess.run(
            [flatpak, "info", app],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def find_native_blender() -> str | None:
    return shutil.which("blender")


@dataclass(frozen=True)
class RuntimeChoice:
    kind: str  # "flatpak" | "native" | "custom"
    prefix: tuple[str, ...]
    label: str


@dataclass(frozen=True)
class Config:
    backend: str = "auto"
    runtime: str = "auto"
    file: str | None = None
    live_file: str | None = None
    flatpak_app: str = DEFAULT_FLATPAK_APP
    cmd_override: str | None = None
    timeout: float = DEFAULT_TIMEOUT
    config_dir: Path = field(default_factory=lambda: Path("~/.config/blender-mcp").expanduser())
    # Explicit override only. None means "ask the selected Blender where its user scripts/add-ons live".
    addons_dir: Path | None = None
    user_env: tuple[tuple[str, str], ...] = ()

    @classmethod
    def from_env(cls) -> Config:
        backend = os.environ.get("BLENDER_MCP_BACKEND", "auto").strip().lower() or "auto"
        if backend not in BACKENDS:
            raise BlenderMcpError(
                "invalid_config",
                f"BLENDER_MCP_BACKEND must be one of {', '.join(BACKENDS)}; got {backend!r}",
            )
        runtime = os.environ.get("BLENDER_MCP_RUNTIME", "auto").strip().lower() or "auto"
        if runtime not in RUNTIMES:
            raise BlenderMcpError(
                "invalid_config",
                f"BLENDER_MCP_RUNTIME must be one of {', '.join(RUNTIMES)}; got {runtime!r}",
            )
        raw_dir = os.environ.get("BLENDER_MCP_CONFIG_DIR", "").strip()
        config_dir = Path(raw_dir).expanduser() if raw_dir else Path("~/.config/blender-mcp").expanduser()
        raw_addons = os.environ.get("BLENDER_MCP_ADDONS_DIR", "").strip()
        addons_dir = Path(raw_addons).expanduser() if raw_addons else None
        user_env = tuple((key, os.environ[key]) for key in PASSTHROUGH_ENV if os.environ.get(key))
        return cls(
            backend=backend,
            runtime=runtime,
            file=os.environ.get("BLENDER_MCP_FILE", "").strip() or None,
            live_file=os.environ.get("BLENDER_MCP_LIVE_FILE", "").strip() or None,
            flatpak_app=os.environ.get("BLENDER_MCP_FLATPAK_APP", DEFAULT_FLATPAK_APP).strip() or DEFAULT_FLATPAK_APP,
            cmd_override=os.environ.get("BLENDER_MCP_BLENDER_CMD", "").strip() or None,
            timeout=_env_float("BLENDER_MCP_TIMEOUT", DEFAULT_TIMEOUT),
            config_dir=config_dir,
            addons_dir=addons_dir,
            user_env=user_env,
        )

    # --- runtime selection -------------------------------------------------------------
    @cached_property
    def runtime_choice(self) -> RuntimeChoice:
        """Resolve custom command -> flatpak -> native according to `runtime`."""
        if self.cmd_override:
            return RuntimeChoice("custom", tuple(shlex.split(self.cmd_override)), f"custom command ({self.cmd_override})")
        if self.runtime in ("auto", "flatpak") and flatpak_app_installed(self.flatpak_app):
            return RuntimeChoice("flatpak", ("flatpak", "run", "--command=blender", self.flatpak_app), f"Flatpak ({self.flatpak_app})")
        if self.runtime == "flatpak":
            raise BlenderMcpError(
                "app_not_found",
                f"Flatpak app {self.flatpak_app} is not installed.",
                hint=(
                    "Install it with `flatpak install flathub org.blender.Blender`, "
                    "or use BLENDER_MCP_RUNTIME=native / set BLENDER_MCP_BLENDER_CMD."
                ),
            )
        native = find_native_blender()
        if native:
            return RuntimeChoice("native", (native,), f"native ({native})")
        raise BlenderMcpError(
            "app_not_found",
            "Blender was not found (no Flatpak app and no native binary on PATH).",
            hint=("Install Flatpak Blender, put a native `blender` binary on PATH, or set BLENDER_MCP_BLENDER_CMD to its full path."),
        )

    def uses_flatpak(self) -> bool:
        """True when commands run through the Flatpak sandbox (affects path rules and user dirs)."""
        if self.cmd_override:
            return False
        if self.runtime == "flatpak":
            return True
        if self.runtime == "native":
            return False
        return flatpak_app_installed(self.flatpak_app)

    def runtime_label(self) -> str:
        try:
            return self.runtime_choice.label
        except BlenderMcpError:
            return "not found"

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
    def paths_cache_path(self) -> Path:
        return self.config_dir / "blender_paths.json"

    # --- processes ---------------------------------------------------------------------
    def build_command(self, args: list[str], *, extra_env: dict[str, str] | None = None) -> tuple[list[str], dict[str, str]]:
        """Return (argv, env) for launching Blender with `args` on the selected runtime."""
        choice = self.runtime_choice
        env = dict(os.environ)
        env.update(extra_env or {})
        if choice.kind == "flatpak":
            cmd = ["flatpak", "run"]
            for key, value in (extra_env or {}).items():
                cmd.append(f"--env={key}={value}")
            cmd += ["--command=blender", self.flatpak_app, *args]
            return cmd, env
        return list(choice.prefix) + list(args), env

    def bridge_extra_env(self) -> dict[str, str]:
        """Environment the bridges need to find the same config directory (and test overrides)."""
        env = {"BLENDER_MCP_CONFIG_DIR": str(self.config_dir)}
        env.update(dict(self.user_env))
        return env
