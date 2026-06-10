"""Fake downstream MCP tool package for ai feature discovery tests.

Importing this package registers a tool as a side effect, mirroring how a
downstream repository (mine-py) would expose tools via ``config.ai.tool_packages``.
"""

from __future__ import annotations

from typing import Any, Dict

from fast_domain.ai.registry import mcp_tool


@mcp_tool(
    name="fake_downstream_tool",
    description="A fake tool registered by a downstream package for tests.",
    input_schema={"type": "object", "properties": {}, "additionalProperties": False},
)
def fake_downstream_tool(arguments: Dict[str, Any]) -> Dict[str, Any]:
    return {"ok": True, "echo": arguments}
