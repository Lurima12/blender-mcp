# PROGRESS.md — blender-mcp

```
STATE
milestone:      M0 spec pack        updated: 2026-12-29        by: agent
done:           approved brief, spec pack, private GitHub repo + initial push
in flight:      none
next:           M1: package skeleton, MCP stdio/HTTP server, unit tests
blocked by:     none
```

## Summary

MCP server for Blender 5.3 Flatpak: typed tools plus Python fallback, headless
and live add-on backends, stdio and authenticated Streamable HTTP,
`uvx`/`pipx`/`.mcpb` packaging, user README, docs, issue templates, and private
GitHub repository `Lurima12/blender-mcp`.

## Milestones

| ID | Outcome | Status |
|---|---|---|
| M0 | Spec pack, local repo, private GitHub repo, initial checkpoint | done 2026-12-29 (`checkpoint-v0.0.1`) |
| M1 | Python package + MCP server (stdio, HTTP auth) + unit tests, no app bridge yet | planned |
| M2 | Blender add-on/headless bridge + tools + real-app headless/live tests + installer/doctor | planned |
| M3 | `.mcpb`, README/docs, issue templates, CI, clean-install + release verification | planned |

## Key decisions

| ID | Decision | Source |
|---|---|---|
| K1 | Python 3.11+ with MCP SDK 2.x (`mcp>=2.4.1,<3`); SDK 2.4.1 requires 3.11+ (verified). | Owner, 2026-12-29 |
| K2 | Private repos `Lurima12/godot-mcp` and `Lurima12/blender-mcp`; local copies in owner workspace. | Owner, 2026-12-29 |
| K3 | Installer installs bridge files with backups; remaining enable/restart step printed. | Owner, 2026-12-29 |
| K4 | MIT license. | Owner, 2026-12-29 |
| K5 | `auto` backend: live when reachable, otherwise headless. | Owner, 2026-12-29 |
| K6 | Tightened docs + checkpoint rule at every milestone and around risky operations. | Owner, 2026-12-29 |
| K7 | Test files live under `~/.cache/blender-mcp-tests/` instead of `/tmp`, because Flatpak apps cannot see host `/tmp`. | Agent, 2026-12-29 |

## File map

- `AGENTS.md`, `INTERFACE.md`, `ARCHITECTURE.md`, `CRITERIA.md` — spec pack.
- `PROGRESS.md`, `CHANGELOG.md` — state and history; updated every checkpoint.
- `src/blender_mcp/`, `src/blender_mcp/addon/` — to be created in M1/M2.
- `tests/`, `scripts/`, `docs/`, `.github/` — to be created in M1/M3.

## Verification log

| Date | Check | Command | Result |
|---|---|---|---|
| 2026-12-29 | App version | `flatpak run --command=blender org.blender.Blender --version` | Blender 5.3.0 |
| 2026-12-29 | Bundled Python | `blender -b --python-expr "import sys; print(sys.version)"` | 3.13.13 |
| 2026-12-29 | User add-ons path | `bpy.utils.user_resource('SCRIPTS')` | `~/.var/app/org.blender.Blender/config/blender/5.3/scripts` |
| 2026-12-29 | Export ops | `dir(bpy.ops.export_scene)`, `dir(bpy.ops.wm)` | `export_scene.gltf`, `export_scene.fbx`, `wm.obj_export`, `wm.stl_export` present |
| 2026-12-29 | Engine assignment | `scene.render.engine='CYCLES'` in `-b` | accepted; enum lists only `BLENDER_EEVEE` |
| 2026-12-29 | MCP SDK version | `pip index versions mcp`; venv import check | 2.4.1 latest; Python >=3.11; `MCPServer` API |
| 2026-12-29 | GitHub auth | `gh auth status` | Logged in as Lurima12, scopes gist, read:org, repo, workflow |

## Assumptions

| ID | Assumption | Must confirm by |
|---|---|---|
| A1 | `~/.config/blender-mcp` is readable/writable inside the Flatpak because `$HOME` is exposed. | M2 headless/live bridge |
| A2 | Flatpak Blender headless can enable a legacy user add-on under `scripts/addons` and save preferences. | M2 installer test |
| A3 | At least one render engine works headlessly under Flatpak without a display; fallback is Workbench/EEVEE/Cycles CPU. | M2 render test |
| A4 | Live `wm.open_mainfile` can re-arm the add-on timer; otherwise live file switching is documented as unsupported. | M2 live test |

## Open questions

None blocking. Future decisions `D1..D4` are tracked in `ARCHITECTURE.md`.

## Known issues

None yet.

## Measurements

| Item | Value | Date |
|---|---|---|
| Headless bridge ready time | TBD | — |
| Render 320×240 duration (engine TBD) | TBD | — |
| Headless test suite duration | TBD | — |

## Credits

Built for the owner by OpenCode. Blender is GPL-licensed; this repository ships
no Blender binaries. The bridge add-on is an independent MIT-licensed add-on.
