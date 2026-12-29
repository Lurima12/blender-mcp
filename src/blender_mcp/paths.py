"""Host path helpers for Blender files, render outputs, and exports."""

from __future__ import annotations

from pathlib import Path

from .config import Config
from .errors import BlenderMcpError

EXPORT_EXTENSIONS = {"glb": ".glb", "gltf": ".gltf", "fbx": ".fbx", "obj": ".obj", "stl": ".stl"}


def require_visible_to_flatpak(path: Path, config: Config, *, label: str = "path") -> None:
    """Flatpak Blender sees $HOME (host) but not host /tmp; native/custom Blender is unrestricted."""
    if not config.uses_flatpak():
        return
    home = Path.home().resolve()
    resolved = path.expanduser().resolve()
    if not resolved.is_relative_to(home):
        raise BlenderMcpError(
            "path_not_visible_to_flatpak",
            f"{label} must be inside your home directory for Flatpak Blender: {resolved}",
            hint="Move the file under $HOME, or use a native Blender (BLENDER_MCP_RUNTIME=native / BLENDER_MCP_BLENDER_CMD).",
        )


def resolve_blend_file(raw: str, config: Config, *, must_exist: bool = True) -> Path:
    """Resolve an input .blend path (absolute or ~) and check Flatpak visibility."""
    if not (raw or "").strip():
        raise BlenderMcpError("invalid_path", "path must not be empty")
    target = Path(raw).expanduser().resolve()
    if target.suffix.lower() != ".blend":
        raise BlenderMcpError("invalid_path", f"Expected a .blend file, got: {raw}")
    if must_exist and not target.is_file():
        raise BlenderMcpError("file_not_found", f".blend file not found: {target}")
    require_visible_to_flatpak(target, config, label="path")
    return target


def _resolve_relative(raw: str, current_file: str | None, config: Config, label: str) -> Path:
    value = (raw or "").strip()
    if not value:
        raise BlenderMcpError("invalid_path", f"{label} must not be empty")
    candidate = Path(value).expanduser()
    if candidate.is_absolute():
        target = candidate.resolve()
    else:
        if not current_file:
            raise BlenderMcpError(
                "relative_path_requires_saved_file",
                f"{label} is relative, but the current .blend file has never been saved.",
                hint="Save the file first (blender_save_file with a path) or pass an absolute output path.",
            )
        target = (Path(current_file).expanduser().resolve().parent / candidate).resolve()
    require_visible_to_flatpak(target, config, label=label)
    return target


def resolve_save_path(raw: str, current_file: str | None, config: Config) -> Path:
    value = (raw or "").strip()
    if not value:
        raise BlenderMcpError("invalid_path", "path must not be empty")
    candidate = Path(value).expanduser()
    if candidate.is_absolute():
        target = candidate.resolve()
    else:
        if not current_file:
            # A relative save target for an unsaved file is relative to $HOME; reject ambiguous cwd paths.
            target = (Path.home() / candidate).resolve()
        else:
            target = (Path(current_file).expanduser().resolve().parent / candidate).resolve()
    if target.suffix == "":
        target = target.with_suffix(".blend")
    elif target.suffix.lower() != ".blend":
        raise BlenderMcpError("invalid_path", f"Expected a .blend save path, got: {raw}")
    if target.exists() and target.is_dir():
        raise BlenderMcpError("invalid_path", f"Save path is a directory: {target}")
    require_visible_to_flatpak(target, config, label="path")
    return target


def resolve_render_output(raw: str, current_file: str | None, config: Config) -> Path:
    target = _resolve_relative(raw, current_file, config, "output_path")
    if target.suffix == "":
        target = target.with_suffix(".png")
    elif target.suffix.lower() != ".png":
        raise BlenderMcpError("invalid_path", f"output_path must end with .png, got: {raw}")
    if target.exists() and target.is_dir():
        raise BlenderMcpError("invalid_path", f"output_path is a directory: {target}")
    return target


def resolve_export_output(raw: str, current_file: str | None, config: Config, fmt: str) -> Path:
    fmt = fmt.lower()
    if fmt not in EXPORT_EXTENSIONS:
        raise BlenderMcpError("invalid_format", f"format must be one of: {', '.join(EXPORT_EXTENSIONS)}")
    target = _resolve_relative(raw, current_file, config, "filepath")
    extension = EXPORT_EXTENSIONS[fmt]
    if target.suffix == "":
        target = target.with_suffix(extension)
    elif target.suffix.lower() != extension:
        raise BlenderMcpError("invalid_path", f"filepath must end with {extension} for format {fmt}, got: {raw}")
    if target.exists() and target.is_dir():
        raise BlenderMcpError("invalid_path", f"filepath is a directory: {target}")
    return target


def truncate_output(text: str, limit: int = 20000) -> str:
    if len(text) <= limit:
        return text
    return f"...[truncated {len(text) - limit} chars]...\n" + text[-limit:]
