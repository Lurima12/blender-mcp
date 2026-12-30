"""Command-line entry point for blender-mcp."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence

from . import __version__
from .config import BACKENDS, RUNTIMES, Config
from .doctor import run_doctor
from .errors import BlenderMcpError
from .http import run_http_server
from .install import install_bridge
from .server import create_server


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="blender-mcp",
        description="MCP server for Blender 5.3 (Flatpak or native): typed tools, Python fallback, headless and live add-on bridges.",
    )
    parser.add_argument("--version", action="version", version=f"blender-mcp {__version__}")
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="Run the MCP server (default command: stdio).")
    serve.add_argument("--transport", choices=("stdio", "http"), default="stdio", help="Transport (default: stdio).")
    serve.add_argument("--host", default="127.0.0.1", help="HTTP bind host (default: 127.0.0.1).")
    serve.add_argument("--port", type=int, default=8766, help="HTTP port (default: 8766).")
    serve.add_argument("--allow-remote", action="store_true", help="Allow binding HTTP to a non-loopback address.")
    serve.add_argument("--allowed-host", action="append", default=[], help="Allowed Host header for HTTP (repeatable).")
    serve.add_argument("--allowed-origin", action="append", default=[], help="Allowed Origin header for HTTP (repeatable).")
    serve.add_argument("--token-file", help="Read the HTTP bearer token from this file (mode 0600).")
    serve.add_argument("--backend", choices=BACKENDS, help="Override BLENDER_MCP_BACKEND for this run.")
    serve.add_argument("--runtime", choices=RUNTIMES, help="Override BLENDER_MCP_RUNTIME for this run (auto, flatpak, native).")
    serve.add_argument("--file", help="Override BLENDER_MCP_FILE for this run.")
    serve.add_argument("--live-file", help="Choose one live Blender when several share a config dir (BLENDER_MCP_LIVE_FILE).")

    install = sub.add_parser("install-bridge", help="Install the live add-on and enable it when Blender is not running.")
    install.add_argument("--runtime", choices=RUNTIMES, help="Override BLENDER_MCP_RUNTIME for this run (auto, flatpak, native).")
    install.add_argument("--no-enable", action="store_true", help="Copy files only; do not change Blender preferences.")
    install.add_argument("--json", action="store_true", help="Print the result as JSON.")

    doctor = sub.add_parser("doctor", help="Check Blender (Flatpak or native), tokens, add-on state, and bridge reachability.")
    doctor.add_argument("--runtime", choices=RUNTIMES, help="Override BLENDER_MCP_RUNTIME for this run.")
    doctor.add_argument("--json", action="store_true", help="Print the report as JSON.")
    return parser


def _run_serve(args: argparse.Namespace) -> int:
    if args.backend:
        os.environ["BLENDER_MCP_BACKEND"] = args.backend
    if args.runtime:
        os.environ["BLENDER_MCP_RUNTIME"] = args.runtime
    if args.file:
        os.environ["BLENDER_MCP_FILE"] = args.file
    if getattr(args, "live_file", None):
        os.environ["BLENDER_MCP_LIVE_FILE"] = args.live_file
    config = Config.from_env()
    server = create_server(config)
    if args.transport == "stdio":
        server.run(transport="stdio")
        return 0
    run_http_server(
        server,
        config,
        host=args.host,
        port=args.port,
        allow_remote=args.allow_remote,
        allowed_hosts=args.allowed_host,
        allowed_origins=args.allowed_origin,
        token_file=args.token_file,
    )
    return 0


def _run_install(args: argparse.Namespace) -> int:
    if args.runtime:
        os.environ["BLENDER_MCP_RUNTIME"] = args.runtime
    result = install_bridge(Config.from_env(), enable=not args.no_enable)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    print(f"Runtime: {result.get('runtime', 'unknown')}")
    print(f"Add-on installed: {result['addon_dir']}")
    if result["backup_path"]:
        print(f"Backup of previous add-on: {result['backup_path']}")
    if result["enabled"] is True:
        print("Add-on enabled in Blender preferences: yes")
    elif result["enable_skipped_reason"] == "blender_running":
        print("Add-on enable step skipped: Blender is currently running")
    elif result["enable_skipped_reason"] == "disabled_by_flag":
        print("Add-on enable step skipped: --no-enable")
    print(f"Live token: {result['token_file']} (mode 600)")
    print(f"Next: {result['next_step']}")
    return 0


def _run_doctor(args: argparse.Namespace) -> int:
    if args.runtime:
        os.environ["BLENDER_MCP_RUNTIME"] = args.runtime
    report = run_doctor(Config.from_env())
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(f"blender-mcp doctor — {'OK' if report['ok'] else 'ISSUES FOUND'}")
        print(f"Blender: {report['blender_version'] or 'not available'}")
        if report.get("blender_error"):
            print(f"  error: {report['blender_error']}")
        print(f"Runtime: {report.get('runtime', {}).get('label', 'unknown')}")
        print(f"Config dir: {report['config_dir']}")
        print(f"Live bridge: {'reachable' if report['live']['reachable'] else 'not reachable'}")
        if report["live"].get("filepath"):
            print(f"  file: {report['live']['filepath']}")
        print(f"Live token: {'present' if report['live']['token_present'] else 'missing'} (secure: {report['live']['token_secure']})")
        print(f"Add-on: installed={report['addon']['installed']} enabled={report['addon']['enabled']}")
        print(f"HTTP token file: {report['http']['token_file']} ({'present' if report['http']['token_present'] else 'not created yet'})")
        for check in report["checks"]:
            print(f"  [{check['status']}] {check['name']}: {check['detail']}")
    return 0 if report["ok"] else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command in (None, "serve"):
            if args.command is None:
                args = parser.parse_args(["serve", *(list(argv) if argv is not None else sys.argv[1:])])
            return _run_serve(args)
        if args.command == "install-bridge":
            return _run_install(args)
        if args.command == "doctor":
            return _run_doctor(args)
        parser.print_help()
        return 2
    except BlenderMcpError as exc:
        print(f"error [{exc.code}]: {exc.message}", file=sys.stderr)
        if exc.hint:
            print(f"hint: {exc.hint}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
