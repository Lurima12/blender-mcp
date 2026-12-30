"""Backend selection and the managed headless Blender session."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

from .bridge import BridgeClient, LiveProbe, normalize_backend, select_live
from .config import SERVICE_NAME, Config
from .errors import BlenderMcpError
from .files import atomic_write_text, ensure_dir, generate_token, read_json
from .paths import resolve_blend_file, resolve_save_path, truncate_output

RUNTIME_ADDON_FILES = ("__init__.py", "server.py", "actions.py")
START_TIMEOUT = 25.0
LIVE_ERROR_HINT = (
    "Start Blender with the add-on enabled: run `blender-mcp install-bridge` once (it installs and enables "
    "the add-on when Blender is not running), then start Blender. Or pass backend='headless'."
)


def stage_runtime(config: Config) -> Path:
    """Copy the add-on package, headless entry, and live worker into the config dir for Blender."""
    destination = ensure_dir(config.runtime_dir, 0o700)
    package_dir = ensure_dir(destination / "blender_mcp_bridge", 0o700)
    addon_files = resources.files("blender_mcp").joinpath("addon")
    targets: list[tuple[object, Path]] = [
        (addon_files.joinpath("blender_mcp_bridge").joinpath(name), package_dir / name) for name in RUNTIME_ADDON_FILES
    ]
    targets.extend(
        [
            (addon_files.joinpath("headless_main.py"), destination / "headless_main.py"),
            (addon_files.joinpath("worker_main.py"), destination / "worker_main.py"),
        ]
    )
    for source, target in targets:
        text = source.read_text(encoding="utf-8")  # type: ignore[union-attr]
        try:
            unchanged = target.exists() and target.read_text(encoding="utf-8") == text
        except OSError:
            unchanged = False
        if not unchanged:
            atomic_write_text(target, text, mode=0o600)
    return destination


def addon_sources() -> dict[str, str]:
    """Return the add-on package files as {relative_name: text}."""
    base = resources.files("blender_mcp").joinpath("addon/blender_mcp_bridge")
    return {name: base.joinpath(name).read_text(encoding="utf-8") for name in RUNTIME_ADDON_FILES}


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class HeadlessSession:
    """One managed `blender -b --factory-startup [file] --python headless_main.py` process."""

    def __init__(self, config: Config, blend_file: Path | None) -> None:
        self.config = config
        self.blend_file = blend_file
        self.port = 0
        self.client: BridgeClient | None = None
        self.proc: subprocess.Popen[bytes] | None = None
        self._log = None
        self.start_seconds: float | None = None
        # Per-session file names let multiple MCP servers share one config dir without racing.
        self.session_id = uuid.uuid4().hex[:10]
        self.token_path = config.config_dir / f"headless-{self.session_id}.token"
        self.port_path = config.config_dir / f"headless-{self.session_id}.port"
        self.ready_path = config.config_dir / f"headless-{self.session_id}.ready"

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _log_tail(self, limit: int = 4000) -> str:
        try:
            data = self.config.headless_log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return truncate_output(data, limit)

    def _remove_runtime_files(self) -> None:
        for path in (self.ready_path, self.token_path, self.port_path):
            try:
                path.unlink()
            except OSError:
                pass

    def start(self) -> None:
        cfg = self.config
        ensure_dir(cfg.config_dir, 0o700)
        stage_runtime(cfg)
        token = generate_token()
        atomic_write_text(self.token_path, token + "\n", mode=0o600)
        self.port = free_port()
        atomic_write_text(self.port_path, f"{self.port}\n", mode=0o644)
        try:
            self.ready_path.unlink()
        except FileNotFoundError:
            pass
        self._log = open(cfg.headless_log_path, "wb")
        try:
            os.chmod(cfg.headless_log_path, 0o600)
        except OSError:
            pass
        args = ["-b", "--factory-startup"]
        if self.blend_file is not None:
            args.append(str(self.blend_file))
        args += ["--python-exit-code", "1", "--python", str(cfg.runtime_dir / "headless_main.py")]
        extra_env = {**cfg.bridge_extra_env(), "BLENDER_MCP_HEADLESS_ID": self.session_id}
        cmd, env = cfg.build_command(args, extra_env=extra_env)
        started = time.monotonic()
        try:
            self.proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=self._log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                env=env,
            )
        except OSError as exc:
            self._close_log()
            self._remove_runtime_files()
            raise BlenderMcpError(
                "app_launch_failed",
                f"Could not launch Blender: {exc}",
                hint="Check that Flatpak and org.blender.Blender are installed, or set BLENDER_MCP_BLENDER_CMD.",
            ) from exc
        deadline = time.monotonic() + START_TIMEOUT
        ready: dict[str, Any] | None = None
        try:
            while time.monotonic() < deadline:
                if self.proc.poll() is not None:
                    raise BlenderMcpError(
                        "headless_start_failed",
                        f"Headless Blender exited during startup (exit code {self.proc.returncode})",
                        details={"output": self._log_tail()},
                    )
                if self.ready_path.exists():
                    data = read_json(self.ready_path)
                    if data and data.get("service") == SERVICE_NAME and data.get("mode") == "headless":
                        ready = data
                        break
                time.sleep(0.05)
            if ready is None:
                raise BlenderMcpError(
                    "headless_start_failed",
                    f"Headless Blender did not become ready within {START_TIMEOUT:g}s",
                    details={"output": self._log_tail()},
                )
            port = int(ready.get("port", 0))
            if port <= 0:
                raise BlenderMcpError("headless_start_failed", "Headless Blender reported an invalid port")
            self.client = BridgeClient(port, token, timeout=cfg.timeout)
            ping = self.client.request("ping", timeout=5.0)
            if ping.get("service") != SERVICE_NAME or ping.get("mode") != "headless":
                raise BlenderMcpError("headless_start_failed", "Headless bridge answered with unexpected identity")
            self.start_seconds = round(time.monotonic() - started, 3)
        except BlenderMcpError:
            self._terminate()
            raise
        except Exception as exc:  # pragma: no cover - defensive startup path
            self._terminate()
            raise BlenderMcpError("headless_start_failed", f"Headless Blender failed to start: {exc}") from exc

    def _close_log(self) -> None:
        if self._log is not None:
            try:
                self._log.close()
            except OSError:
                pass
            self._log = None

    def _terminate(self) -> None:
        proc = self.proc
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError, OSError):
                try:
                    proc.terminate()
                except OSError:
                    pass
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError, OSError):
                    try:
                        proc.kill()
                    except OSError:
                        pass
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
        self._close_log()
        self._remove_runtime_files()
        self.client = None

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None and self.client is not None:
            try:
                self.client.request("shutdown", timeout=2.0)
            except BlenderMcpError:
                pass
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        self._terminate()
        self.proc = None

    def request(self, action: str, params: dict[str, Any] | None = None, *, timeout: float | None = None) -> dict[str, Any]:
        if not self.alive or self.client is None:
            raise BlenderMcpError(
                "headless_not_running",
                "The managed headless Blender process is not running.",
                hint="Call blender_get_state again to restart it, or check ~/.config/blender-mcp/headless.log.",
            )
        return self.client.request(action, params, timeout=timeout)


@dataclass
class ResolvedBackend:
    mode: str
    client: BridgeClient
    live: LiveProbe | None = None

    def request(self, action: str, params: dict[str, Any] | None = None, *, timeout: float | None = None) -> dict[str, Any]:
        return self.client.request(action, params, timeout=timeout)


class BackendManager:
    """Resolves auto/live/headless, serializes switches, owns the headless session."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self._lock = threading.RLock()
        self._headless: HeadlessSession | None = None

    def _requested(self, backend: str) -> str:
        value = normalize_backend(backend)
        if value == "auto" and self.config.backend in ("live", "headless"):
            return self.config.backend
        return value

    def _start_headless_locked(self, blend_file: Path | None) -> ResolvedBackend:
        if self._headless is not None:
            self._headless.stop()
            self._headless = None
        session = HeadlessSession(self.config, blend_file)
        session.start()
        self._headless = session
        return ResolvedBackend("headless", session.client, None)  # type: ignore[arg-type]

    def _ensure_headless_locked(self) -> ResolvedBackend:
        if self._headless is not None:
            if self._headless.alive:
                return ResolvedBackend("headless", self._headless.client, None)  # type: ignore[arg-type]
            previous_file = self._headless.blend_file
            self._headless.stop()
            self._headless = None
            return self._start_headless_locked(previous_file)
        configured = self.config.file
        blend_file = None
        if configured:
            blend_file = resolve_blend_file(configured, self.config, must_exist=True)
        return self._start_headless_locked(blend_file)

    def resolve(self, backend: str = "auto") -> ResolvedBackend:
        with self._lock:
            requested = self._requested(backend)
            if requested in ("auto", "live"):
                probe = select_live(self.config)
                if probe is not None:
                    return ResolvedBackend("live", probe.client, probe)
                if requested == "live":
                    raise BlenderMcpError("live_bridge_unavailable", "No live Blender add-on bridge is answering.", hint=LIVE_ERROR_HINT)
            return self._ensure_headless_locked()

    def _guard_discard(self, resolved: ResolvedBackend, discard_unsaved: bool) -> None:
        state = resolved.request("state")
        if state.get("dirty") and not discard_unsaved:
            raise BlenderMcpError(
                "unsaved_changes",
                "The current Blender file has unsaved changes.",
                hint="Save it first with blender_save_file, or pass discard_unsaved=true to throw those changes away.",
            )

    def open_file(self, path: str, backend: str = "auto", discard_unsaved: bool = False) -> ResolvedBackend:
        target = resolve_blend_file(path, self.config, must_exist=True)
        with self._lock:
            requested = self._requested(backend)
            if requested in ("auto", "live"):
                probe = select_live(self.config)
                if probe is not None:
                    probe.client.request("file.open", {"path": str(target), "discard_unsaved": bool(discard_unsaved)})
                    return ResolvedBackend("live", probe.client, probe)
                if requested == "live":
                    raise BlenderMcpError("live_bridge_unavailable", "No live Blender add-on bridge is answering.", hint=LIVE_ERROR_HINT)
            if self._headless is not None:
                if self._headless.alive:
                    self._guard_discard(ResolvedBackend("headless", self._headless.client), discard_unsaved)  # type: ignore[arg-type]
                    return self._start_headless_locked(target)
                return self._start_headless_locked(target)
            return self._start_headless_locked(target)

    def save_file(self, path: str | None, backend: str = "auto") -> dict[str, Any]:
        with self._lock:
            resolved = self.resolve(backend)
            if path:
                state = resolved.request("state")
                current = state.get("filepath") or None
                target = resolve_save_path(path, current, self.config)
                params: dict[str, Any] = {"path": str(target)}
            else:
                params = {}
            result = resolved.request("file.save", params)
            result["backend"] = resolved.mode
            return result

    def get_state(self, backend: str = "auto") -> dict[str, Any]:
        with self._lock:
            resolved = self.resolve(backend)
            state = resolved.request("state")
            state["backend"] = resolved.mode
            state["managed_headless"] = bool(self._headless is not None and self._headless.alive)
            state["live_available"] = resolved.mode == "live"
            if self._headless is not None and self._headless.start_seconds is not None and resolved.mode == "headless":
                state["headless_start_seconds"] = self._headless.start_seconds
            return state

    def headless_pid(self) -> int | None:
        if self._headless is not None and self._headless.alive and self._headless.proc is not None:
            return self._headless.proc.pid
        return None

    def close(self) -> None:
        with self._lock:
            if self._headless is not None:
                self._headless.stop()
                self._headless = None
