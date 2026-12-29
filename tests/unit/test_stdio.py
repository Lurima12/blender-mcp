from __future__ import annotations

import asyncio
import os
import sys

from mcp import Client
from mcp.client.stdio import StdioServerParameters


def _env(tmp_path):
    env = dict(os.environ)
    env["BLENDER_MCP_CONFIG_DIR"] = str(tmp_path / "cfg")
    env["BLENDER_MCP_BACKEND"] = "auto"
    env.pop("BLENDER_MCP_FILE", None)
    env.pop("BLENDER_MCP_BLENDER_CMD", None)
    return env


def test_stdio_lists_tools_and_validates_inputs_without_launching_blender(tmp_path):
    async def check():
        params = StdioServerParameters(command=sys.executable, args=["-m", "blender_mcp"], env=_env(tmp_path))
        async with Client(params) as client:
            tools = await client.list_tools()
            names = [tool.name for tool in tools.tools]
            assert len(names) == 18
            assert names[0] == "blender_backup_file" and "blender_get_state" in names and "blender_execute_python" in names
            for tool in tools.tools:
                assert "backend" in tool.input_schema["properties"]
            state_tool = next(tool for tool in tools.tools if tool.name == "blender_get_state")
            assert state_tool.input_schema["properties"]["backend"]["enum"] == ["auto", "live", "headless"]

            missing = await client.call_tool("blender_open_file", {"path": str(tmp_path / "missing.blend")})
            assert missing.is_error is True
            assert "file_not_found" in missing.content[0].text

            wrong_type = await client.call_tool("blender_open_file", {"path": str(tmp_path / "not-a-blend.txt")})
            assert wrong_type.is_error is True
            assert "invalid_path" in wrong_type.content[0].text

            bad = await client.call_tool("blender_get_state", {"backend": "bogus"})
            assert bad.is_error is True

    asyncio.run(check())
