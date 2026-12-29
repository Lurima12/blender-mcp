"""Loopback-only JSON-line bridge server for Blender (stdlib only).

Socket threads parse requests and wait for the main thread to execute them.
All `bpy` access stays on Blender's main thread: the live add-on polls from a
persistent `bpy.app.timers` callback, and the headless script polls from its
main loop.
"""

from __future__ import annotations

import hmac
import json
import os
import queue
import socket
import tempfile
import threading
from dataclasses import dataclass, field

MAX_LINE_BYTES = 8 * 1024 * 1024
MAX_RESPONSE_CHARS = 32 * 1024 * 1024
SERVICE_NAME = "blender-mcp"


@dataclass
class PendingRequest:
    request_id: object
    action: str
    params: dict
    event: threading.Event = field(default_factory=threading.Event)
    response: dict | None = None


def _error(request_id: object, code: str, message: str) -> dict:
    return {"id": request_id, "ok": False, "error": {"code": code, "message": message}}


def _secure_eq(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def write_json_atomic(path: str, data: dict) -> bool:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".blender-mcp-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return False


class BridgeServer:
    """One request per TCP connection; results are computed by the main thread."""

    def __init__(self, actions, *, mode: str = "headless", allow_shutdown: bool = False) -> None:
        self.actions = actions
        self.mode = mode
        self.allow_shutdown = allow_shutdown
        self.token = ""
        self.port = 0
        self.running = False
        self.stop_event = threading.Event()
        self._sock: socket.socket | None = None
        self._accept_thread: threading.Thread | None = None
        self._pending: queue.Queue[PendingRequest] = queue.Queue()
        self._shutdown_after_reply = False
        self._clients: list[threading.Thread] = []

    def start(self, port: int, token: str) -> int:
        self.token = token
        self._shutdown_after_reply = False
        self.stop_event.clear()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", int(port)))
        sock.listen(16)
        sock.settimeout(0.2)
        self._sock = sock
        self.port = int(sock.getsockname()[1])
        self.running = True
        self._accept_thread = threading.Thread(target=self._accept_loop, name="blender-mcp-accept", daemon=True)
        self._accept_thread.start()
        return self.port

    def _accept_loop(self) -> None:
        sock = self._sock
        while self.running and not self.stop_event.is_set() and sock is not None:
            try:
                conn, _addr = sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            thread = threading.Thread(target=self._handle_connection, args=(conn,), name="blender-mcp-client", daemon=True)
            thread.start()
            self._clients.append(thread)

    def _handle_connection(self, conn: socket.socket) -> None:
        close_after = False
        with conn:
            try:
                conn.settimeout(10.0)
                chunks: list[bytes] = []
                size = 0
                while True:
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    newline = chunk.find(b"\n")
                    if newline != -1:
                        chunks.append(chunk[:newline])
                        break
                    chunks.append(chunk)
                    size += len(chunk)
                    if size > MAX_LINE_BYTES:
                        response = _error(None, "request_too_large", f"Request line exceeds {MAX_LINE_BYTES} bytes")
                        self._send(conn, response)
                        return
                raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
                if not raw:
                    return
                try:
                    request = json.loads(raw)
                except ValueError:
                    self._send(conn, _error(None, "invalid_request", "Request must be a JSON object"))
                    return
                if not isinstance(request, dict):
                    self._send(conn, _error(None, "invalid_request", "Request must be a JSON object"))
                    return
                response, close_after = self._route(request)
                self._send(conn, response)
            except OSError:
                return
            finally:
                if close_after and self.allow_shutdown and self._shutdown_after_reply:
                    # Give the reply a moment to leave the socket buffer before stopping the main loop.
                    self.stop_event.wait(0.05)
                    self.running = False
                    self.stop_event.set()

    def _route(self, request: dict) -> tuple[dict, bool]:
        request_id = request.get("id")
        supplied = str(request.get("token", ""))
        if not self.token or not _secure_eq(supplied, self.token):
            return _error(request_id, "unauthorized", "Missing or invalid bridge token"), True
        action = str(request.get("action", ""))
        params = request.get("params", {})
        if not isinstance(params, dict):
            return _error(request_id, "invalid_params", "params must be a JSON object"), True
        if action == "shutdown":
            if self.allow_shutdown:
                self._shutdown_after_reply = True
                return {"id": request_id, "ok": True, "result": {"shutting_down": True}}, True
            return _error(
                request_id, "unsupported", "This bridge is attached to a running Blender session and cannot be shut down remotely"
            ), False
        pending = PendingRequest(request_id=request_id, action=action, params=params)
        self._pending.put(pending)
        pending.event.wait()
        return (pending.response or _error(request_id, "internal_error", "No response produced")), False

    def _send(self, conn: socket.socket, response: dict) -> None:
        text = json.dumps(response, separators=(",", ":"), ensure_ascii=False)
        if len(text) > MAX_RESPONSE_CHARS:
            text = json.dumps(
                _error(response.get("id"), "response_too_large", "Response exceeds the bridge limit"),
                separators=(",", ":"),
            )
        conn.sendall((text + "\n").encode("utf-8"))

    def process_pending_once(self, *, block: bool = False, timeout: float = 0.05) -> bool:
        """Main-thread pump: execute at most one queued request. Returns True if one ran."""
        try:
            pending = self._pending.get(timeout=timeout) if block else self._pending.get_nowait()
        except queue.Empty:
            return False
        try:
            result = self.actions.dispatch(pending.action, pending.params)
            if not isinstance(result, dict) or "ok" not in result:
                result = {"ok": False, "error": {"code": "internal_error", "message": "Action returned an invalid response"}}
        except Exception as exc:  # keep the main loop alive even if an action misbehaves
            result = {"ok": False, "error": {"code": "internal_error", "message": f"{type(exc).__name__}: {exc}"}}
        if result.get("ok", False):
            response = {"id": pending.request_id, "ok": True, "result": result.get("result", {})}
        else:
            response = {
                "id": pending.request_id,
                "ok": False,
                "error": result.get("error", {"code": "internal_error", "message": "Unknown failure"}),
            }
        pending.response = response
        pending.event.set()
        return True

    def stop(self) -> None:
        self.running = False
        self.stop_event.set()
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        if self._accept_thread is not None and self._accept_thread.is_alive():
            self._accept_thread.join(timeout=1.0)
