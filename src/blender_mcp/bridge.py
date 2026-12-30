"""Loopback JSON-line bridge client and live-bridge discovery."""

from __future__ import annotations

import json
import socket
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import SERVICE_NAME, Config
from .errors import BlenderMcpError
from .files import read_json, read_token

MAX_RESPONSE_BYTES = 64 * 1024 * 1024


@dataclass(frozen=True)
class LiveInfo:
    port: int
    pid: int
    filepath: str
    blender_version: str
    started_at: str


def normalize_backend(backend: str) -> str:
    value = (backend or "auto").strip().lower()
    if value not in ("auto", "live", "headless"):
        raise BlenderMcpError("invalid_backend", "backend must be one of: auto, live, headless")
    return value


def _parse_live_file(path: Path) -> LiveInfo | None:
    data = read_json(path)
    if not data or data.get("service") != SERVICE_NAME or data.get("mode") != "live":
        return None
    try:
        port = int(data["port"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (1 <= port <= 65535):
        return None
    return LiveInfo(
        port=port,
        pid=int(data.get("pid", 0) or 0),
        filepath=str(data.get("filepath", "")),
        blender_version=str(data.get("blender_version", "")),
        started_at=str(data.get("started_at", "")),
    )


def read_live_infos(config: Config) -> list[LiveInfo]:
    """Read all per-instance discovery files (live-<pid>.json); fall back to legacy live.json."""
    infos: list[LiveInfo] = []
    for path in sorted(config.config_dir.glob("live-*.json")):
        info = _parse_live_file(path)
        if info is not None:
            infos.append(info)
    if infos:
        return infos
    legacy = _parse_live_file(config.live_info_path)
    return [legacy] if legacy is not None else []


def read_live_info(config: Config) -> LiveInfo | None:
    infos = read_live_infos(config)
    return infos[0] if infos else None


@dataclass
class LiveProbe:
    info: LiveInfo
    token: str
    client: BridgeClient
    ping: dict[str, Any]


def probe_live_instances(config: Config, timeout: float = 0.5) -> list[LiveProbe]:
    """Return every live add-on that answers ping. Never raises for stale/missing bridges."""
    infos = read_live_infos(config)
    if not infos:
        return []
    try:
        token = read_token(config.live_token_path)
    except BlenderMcpError:
        return []
    if not token:
        return []
    probes: list[LiveProbe] = []
    for info in infos:
        client = BridgeClient(info.port, token, timeout=max(timeout, 0.2))
        try:
            ping = client.request("ping", timeout=timeout)
        except BlenderMcpError:
            continue
        if isinstance(ping, dict) and ping.get("service") == SERVICE_NAME and ping.get("mode") == "live":
            probes.append(LiveProbe(info=info, token=token, client=client, ping=ping))
    return probes


def _same_file(a: str, b: str) -> bool:
    if not a or not b:
        return a == b
    try:
        return Path(a).expanduser().resolve() == Path(b).expanduser().resolve()
    except OSError:
        return a == b


def select_live(config: Config, timeout: float = 0.5) -> LiveProbe | None:
    """Pick the live Blender, using BLENDER_MCP_LIVE_FILE when several are running.

    Raises multiple_live_sessions when more than one Blender answers and no selector is configured.
    """
    probes = probe_live_instances(config, timeout)
    if not probes:
        return None
    if config.live_file:
        for probe in probes:
            if _same_file(probe.info.filepath, config.live_file):
                return probe
        return None
    if len(probes) > 1:
        files = [p.info.filepath or "(unsaved)" for p in probes]
        ports = [p.info.port for p in probes]
        raise BlenderMcpError(
            "multiple_live_sessions",
            f"{len(probes)} live Blender windows are answering; choose one with BLENDER_MCP_LIVE_FILE.",
            hint=(
                "Set BLENDER_MCP_LIVE_FILE=/path/to/file.blend (or pass --live-file /path), or use "
                "backend='headless'. Open files: " + "; ".join(files)
            ),
            details={"files": files, "ports": ports},
        )
    return probes[0]


def probe_live(config: Config, timeout: float = 0.5) -> LiveProbe | None:
    """Backward-compatible single-instance helper: returns the probe only when exactly one answers."""
    probes = probe_live_instances(config, timeout)
    return probes[0] if len(probes) == 1 else None


class BridgeClient:
    """One request per TCP connection, one JSON line each way. Loopback only."""

    def __init__(self, port: int, token: str, *, timeout: float = 30.0) -> None:
        self.port = port
        self._token = token
        self.timeout = timeout

    def request(self, action: str, params: dict[str, Any] | None = None, *, timeout: float | None = None) -> dict[str, Any]:
        wait = self.timeout if timeout is None else timeout
        request_id = uuid.uuid4().hex[:12]
        payload = (
            json.dumps(
                {"id": request_id, "token": self._token, "action": action, "params": params or {}},
                separators=(",", ":"),
            ).encode("utf-8")
            + b"\n"
        )
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=min(wait, 5.0)) as sock:
                sock.settimeout(wait)
                sock.sendall(payload)
                chunks: list[bytes] = []
                size = 0
                while True:
                    chunk = sock.recv(65536)
                    if not chunk:
                        break
                    newline = chunk.find(b"\n")
                    if newline != -1:
                        chunks.append(chunk[:newline])
                        break
                    chunks.append(chunk)
                    size += len(chunk)
                    if size > MAX_RESPONSE_BYTES:
                        raise BlenderMcpError("bridge_protocol_error", "Bridge response exceeded the size limit")
        except TimeoutError as exc:
            raise BlenderMcpError(
                "bridge_timeout",
                f"The Blender bridge did not answer '{action}' within {wait:g}s. Check the editor or headless log.",
            ) from exc
        except OSError as exc:
            raise BlenderMcpError(
                "bridge_unreachable",
                f"Could not reach the Blender bridge on 127.0.0.1:{self.port}: {exc.strerror or exc}",
            ) from exc
        raw = b"".join(chunks)
        if not raw:
            raise BlenderMcpError("bridge_protocol_error", "The Blender bridge closed the connection without replying")
        try:
            response = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise BlenderMcpError("bridge_protocol_error", "The Blender bridge returned invalid JSON") from exc
        if not isinstance(response, dict) or response.get("id") != request_id:
            raise BlenderMcpError("bridge_protocol_error", "The Blender bridge returned an unexpected response id")
        if not response.get("ok", False):
            error = response.get("error") or {}
            raise BlenderMcpError(
                str(error.get("code", "bridge_error")),
                str(error.get("message", "The Blender bridge reported an error")),
            )
        result = response.get("result", {})
        if not isinstance(result, dict):
            raise BlenderMcpError("bridge_protocol_error", "The Blender bridge returned a non-object result")
        return result
