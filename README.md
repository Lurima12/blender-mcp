# blender-mcp

Let an AI assistant work inside Blender 5.3. `blender-mcp` is a
[Model Context Protocol](https://modelcontextprotocol.io) server for Blender
installed as a **Flatpak or a native Linux build**. It works with any
MCP-capable client: Claude, ChatGPT, Cursor, Grok, and others.

## 1. What it does

- **Typed tools** for scenes, objects (mesh primitives, cameras, lights,
  empties), materials, rendering PNG images, exporting GLB/glTF/FBX/OBJ/STL,
  and opening/saving `.blend` files.
- **A Python fallback** (`blender_execute_python`) for everything the typed
  tools do not cover. Pass `read_only=true` for inspection-only code so the
  session is not marked dirty or given an undo step.
- **Two ways to work, live first:**
  - **Live** — edits the Blender window you already have open through a small
    add-on bridge, so you can watch changes happen. In live mode, render and
    export run in a background Blender worker from a temporary snapshot, so the
    Blender UI and the bridge stay responsive.
  - **Headless** — a background Blender process for automation or when no GUI
    is running.
  - In the default `auto` mode, the server **always uses the live Blender
    first** and only falls back to headless when no live add-on bridge answers.
- **Undo steps + backup snapshots:** live typed edits push Blender undo steps
  (add/update/delete object, material create/assign, scene create, render
  settings, Python; verified with undo and redo), and `blender_backup_file`
  saves a `.blend` snapshot of the current session (including unsaved edits)
  under the config backups folder.
- **stdio** for local clients and **Streamable HTTP with required bearer
  authentication** for remote-capable clients.

Things you can ask your assistant:

> "In the Blender window I have open, add a red glossy cube at
> `(0, 0, 1)`, a camera looking at it, and a warm key light. Then save it."

> "Create a new scene called ProductShot, add a plane and a torus, give the
> torus a metallic material, and render 1280×720 with Cycles to
> `renders/hero.png`."

> "Export the current scene as `exports/prop.glb` and `exports/prop.fbx`."

> "Use Python to make a 5×5 grid of small cubes with random colors."

> "Open `~/Blender/props.blend`, list the objects in the active scene, and
> tell me which ones have no material."

## 2. Requirements

- Linux with **Blender 5.3**, either:
  - **Flatpak** (`org.blender.Blender`):
    ```bash
    flatpak install flathub org.blender.Blender
    flatpak run --command=blender org.blender.Blender --version
    ```
    Tested with Blender 5.3.0. Compatibility with Blender 4.x is deferred for
    now (untested); 5.3 is the supported version.
  - **Native build**, with `blender` on your `PATH` (or any executable via
    `BLENDER_MCP_BLENDER_CMD=/full/path/to/blender`).
  - If **both** are installed, `auto` uses the Flatpak app. Force native with
    `BLENDER_MCP_RUNTIME=native` (or `blender-mcp serve --runtime native`), or
    force Flatpak with `BLENDER_MCP_RUNTIME=flatpak`. `blender-mcp doctor` shows
    which runtime and executable are active.
- An MCP client.
- [`uv`](https://docs.astral.sh/uv/) (recommended, installs Python for you) or
  [`pipx`](https://pipx.pypa.io/) with Python 3.11 or newer.
- For live mode (recommended): the **Blender MCP Bridge** add-on, installed by
  `blender-mcp install-bridge`, and a graphical Blender session. The installer
  asks the selected Blender where its user add-ons live, so the same command
  works for Flatpak and native installs and different Blender versions.
- Rendering uses whatever render device Blender can use (EEVEE, Cycles CPU/GPU,
  or Workbench). Export uses Blender's bundled glTF/FBX/OBJ/STL exporters.

This repository is private. Sign in to GitHub once with `gh auth login`
(choose HTTPS) so `uvx`, `pipx`, and `git` can read it.

## 3. Quick install

### Option A — uvx (recommended)

```bash
# Verify it starts (downloads and caches the server):
uvx --from git+https://github.com/Lurima12/blender-mcp.git blender-mcp --version

# Optional: install it as a command so clients start faster:
uv tool install --from git+https://github.com/Lurima12/blender-mcp.git blender-mcp
```

### Option B — pipx

```bash
pipx install git+https://github.com/Lurima12/blender-mcp.git
pipx ensurepath
# Open a new terminal, then:
blender-mcp --version
```

### Option C — Claude Desktop bundle (`.mcpb`)

Download `blender-mcp.mcpb` from the
[latest release](https://github.com/Lurima12/blender-mcp/releases/latest) and
open it with Claude Desktop. The bundle uses Claude's `uv` runtime and asks for
no separate Python install. You can also build it yourself with
`bash scripts/build-dist.sh`.

### Turn on live Blender control (recommended)

Headless mode works right away, but live mode is the best experience: you see
every change in your open Blender window. Install the add-on:

```bash
blender-mcp install-bridge
```

- If Blender is **not running**, the installer detects the user add-ons folder
  from the selected Blender, copies the add-on, **enables it in Blender's
  preferences automatically**, and then you just start Blender. Use
  `--runtime native` or `--runtime flatpak` to choose when both are installed.
- If Blender **is already running**, the installer copies the add-on but leaves
  preferences alone. Close Blender, reopen it, and make sure **Blender MCP
  Bridge** is enabled in `Edit > Preferences > Add-ons`.
- The bridge starts with Blender and prints
  `Blender MCP Bridge: live bridge listening` in the terminal or Info editor
  console. The installer can be run again safely.

### Check your setup

```bash
blender-mcp doctor
```

This checks the Flatpak app, token file permissions, whether the add-on is
installed and enabled, and whether a live bridge is answering. It never prints
secret values.

## 4. Setup per client

Use **one** of the examples below. If the client is a desktop app and cannot
find `uvx` or `blender-mcp`, replace the command with the full path printed by
`which uvx` (usually `~/.local/bin/uvx`) or `which blender-mcp`. Keep
`"blender-mcp"` as the final argument of the `uvx --from ...` call.

### Claude Desktop

- **Easiest:** use the `.mcpb` bundle from Option C above.
- **Or edit the config file** (`~/.config/Claude/claude_desktop_config.json`
  on Linux):
  ```json
  {
    "mcpServers": {
      "blender": {
        "command": "uvx",
        "args": [
          "--from",
          "git+https://github.com/Lurima12/blender-mcp.git",
          "blender-mcp"
        ]
      }
    }
  }
  ```
  Restart Claude Desktop after saving.

### Claude Code

```bash
claude mcp add blender -- uvx --from git+https://github.com/Lurima12/blender-mcp.git blender-mcp
```

### Cursor

Add to `~/.cursor/mcp.json` (or `.cursor/mcp.json` in a project):

```json
{
  "mcpServers": {
    "blender": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/Lurima12/blender-mcp.git",
        "blender-mcp"
      ]
    }
  }
}
```

### ChatGPT and other remote-only clients (Streamable HTTP)

Remote-only clients need an HTTPS URL. Run the server in HTTP mode; it binds to
localhost and requires a bearer token:

```bash
blender-mcp serve --transport http --host 127.0.0.1 --port 8766
```

- URL: `http://127.0.0.1:8766/mcp`
- Header: `Authorization: Bearer <token>`
- The token is created on first start with mode `600` at
  `~/.config/blender-mcp/http.token` (read it with
  `cat ~/.config/blender-mcp/http.token`). To use your own token instead, set
  `BLENDER_MCP_HTTP_TOKEN` or pass `--token-file`.
- For a client on the same machine, use an SSH tunnel if it needs a URL it can
  reach: `ssh -L 8766:127.0.0.1:8766 you@your-pc`.
- For a cloud client such as ChatGPT, put a TLS reverse proxy (Caddy, nginx) in
  front of the local server so the public URL is `https://mcp.example.com/mcp`.
  See [Remote HTTP setup](docs/DEVELOPMENT.md#remote-http-setup) for an example
  and the risks.
- Do **not** expose port 8766 directly to the internet over plain HTTP. Anyone
  with the URL and token can control Blender on your machine.

### Other MCP clients (Grok, Windsurf, and others)

- **Local clients:** use the stdio JSON block from Cursor above wherever the
  client stores MCP servers (`command`: `uvx`, `args`: `--from`, repo URL,
  `blender-mcp`).
- **Remote clients:** start HTTP mode as shown above and configure the client
  with the URL and `Authorization: Bearer <token>` header.

## 5. Safety notes

- **The assistant can change real files and your open Blender scene.** It can
  create, modify, and delete scenes, objects, materials, and data blocks; run
  arbitrary Python with Blender's privileges; overwrite render and export
  outputs; and save over `.blend` files.
- **Back up your projects first.** Live typed edits push undo steps (one per
  tool call; Ctrl+Z reverts them), and `blender_execute_python` pushes one undo
  step after running. Undo in Blender is still not a substitute for version
  control: use `blender_backup_file` (saves a `.blend` snapshot under
  `~/.config/blender-mcp/backups/files/`) or save a copy before large changes.
  Background worker render/export results do not add undo steps for the output
  files themselves.
- **Unsaved changes are protected, not automatically saved.** Opening another
  file (or switching the headless process) is refused while the bridge knows
  about unsaved edits, unless you ask it to discard them with
  `discard_unsaved=true`. `blender_execute_python` is treated as a possible
  edit, so it marks the file dirty unless you pass `read_only=true`. Save
  deliberately with `blender_save_file`.
- **Render settings persist.** `blender_render_image` changes the active
  scene's camera, engine, resolution, and samples when you pass those arguments.
- **Live render/export uses a temporary snapshot.** In live mode the server
  writes a hidden temporary `.blend` copy, runs a second background Blender
  process on it, and deletes the copy afterwards. It needs extra memory/GPU while
  running; the helper process ignores your add-ons/preferences. If the saved
  `.blend` folder is read-only, the snapshot goes to the server config folder
  with `relative_remap=True`, so relative asset paths still point at the
  original files. Pass `execution="main_thread"` to `blender_render_image` /
  `blender_export_scene` to run synchronously in the live GUI instead (blocks
  the UI, no second process). Worker timeouts kill the helper and remove the
  temporary snapshot/job/result files.
- **Multiple live Blender windows:** each add-on writes `live-<pid>.json` (plus
  legacy `live.json`). If several Blender windows answer, select one with
  `BLENDER_MCP_LIVE_FILE=/path/to/file.blend` (or `--live-file`) or the tool
  returns `multiple_live_sessions` listing the open files instead of guessing.
- **Python execution is unrestricted** inside Blender and runs with your user
  permissions. Only connect clients you trust.
- **Tokens are passwords.** Bridge traffic stays on `127.0.0.1`,
  `~/.config/blender-mcp/live.token` is mode `600`, and HTTP always requires a
  bearer token. Never commit or paste tokens, and use TLS for remote access.
- **Concurrent MCP servers / windows:** headless sessions use per-session
  `headless-<id>.token/port/ready` files, and each live Blender writes
  `live-<pid>.json`; multiple servers/windows can share one config folder.
  Select a live window with `BLENDER_MCP_LIVE_FILE` when more than one answers.
- **File location:** Flatpak Blender can read and write files under your home
  directory, but not host `/tmp`; keep `.blend` files and outputs under your
  home folder in Flatpak mode. Native Blender has no such restriction.

## 6. Troubleshooting

| Symptom | Fix |
|---|---|
| `blender-mcp: command not found` | Open a new terminal after `pipx ensurepath`, or run `uv tool install --from git+https://github.com/Lurima12/blender-mcp.git blender-mcp`. In GUI clients use the full path from `which uvx` or `which blender-mcp`. |
| `app_not_found` / Blender not found | Flatpak: install it with `flatpak install flathub org.blender.Blender`; confirm `flatpak run --command=blender org.blender.Blender --version` prints 5.3.x. Native: put an executable `blender` on `PATH`, or set `BLENDER_MCP_BLENDER_CMD=/full/path/to/blender`. Run `blender-mcp doctor` to see the selected runtime. |
| Both native and Flatpak Blender are installed; wrong one is used | `auto` prefers Flatpak. Use `BLENDER_MCP_RUNTIME=native` (or `flatpak`), or pass `--runtime native` to `blender-mcp install-bridge` / `serve` / `doctor`. |
| `multiple_live_sessions` when several Blender windows are open | Set `BLENDER_MCP_LIVE_FILE=/path/to/file.blend` (or `blender-mcp serve --live-file /path`) to choose one, or use `backend="headless"`. `blender-mcp doctor` lists the instances. |
| Installer cannot detect the add-ons folder (`addon_path_detection_failed`) | The selected Blender did not start. Check `blender-mcp doctor`; update `doctor`'s add-on path hint. Set `BLENDER_MCP_ADDONS_DIR` explicitly if you use an unusual build. |
| Client cannot fetch the repository | It is private. Run `gh auth login` and `gh auth setup-git` for your user, then retry `uvx ...`. |
| Live bridge is not detected (`live_bridge_unavailable`) | Run `blender-mcp install-bridge`. If Blender was already open, close and restart it, then check `Edit > Preferences > Add-ons` and enable **Blender MCP Bridge** if needed. `blender-mcp doctor` shows installed/enabled/reachable state. Ask the assistant to use `backend="live"` to diagnose; `auto` falls back to headless. |
| Installer said it skipped enabling the add-on | Blender was running, so preferences were not touched. Close Blender, reopen it, and enable **Blender MCP Bridge** under `Edit > Preferences > Add-ons` (or run `blender-mcp install-bridge` again while Blender is closed). |
| `unsaved_changes` when opening a file | Save the current `.blend` first, or ask the assistant to open it with `discard_unsaved=true` if you want to throw those edits away. |
| `relative_path_requires_saved_file` | Save the `.blend` file first (or pass an absolute output path). Relative render/export paths resolve against the saved file's folder. |
| Render fails (`no_camera` / `render_failed`) | Add a camera (`blender_add_object` with `object_type="CAMERA"`) or pass `camera=<name>`. Check the error text for Blender's message. Cycles is a reliable default engine. |
| Export fails (`export_failed`) | Check the active scene has mesh objects and the output path is writable. For `selected_only=true`, select objects in Blender first. |
| `python_runtime_error` | The traceback is in the error message; fix the Python code and retry. |
| Token permission error | Re-run `blender-mcp install-bridge` to repair `live.token`, or `chmod 600 ~/.config/blender-mcp/http.token`. |
| HTTP client gets `401 Unauthorized` | Send `Authorization: Bearer <token>`, using the token from `~/.config/blender-mcp/http.token` (or `BLENDER_MCP_HTTP_TOKEN`). |
| Stale live bridge after a Blender crash | `auto` ignores a stale `live.json` and starts headless. Restart Blender or run `blender-mcp doctor` to inspect. |
| Anything else | Run `blender-mcp doctor` and include its output (no secrets) in a bug report. |

## 7. Feedback

Found a bug or want a tool added? Open an issue:
**https://github.com/Lurima12/blender-mcp/issues**

The issue templates ask for `blender-mcp doctor` output, your Blender version,
and the steps to reproduce. Never include tokens or private `.blend` content.
Tool reference and developer details live in [`docs/TOOLS.md`](docs/TOOLS.md)
and [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md). Known limitations and the
2026-12-30 work plan are tracked in
[Remaining limitations and backlog](docs/DEVELOPMENT.md#remaining-limitations-and-backlog-2026-12-30).
