"""Built-in MCP tool packages for the ai feature."""

from __future__ import annotations

from fast_domain.ai.registry import ToolAnnotations

# Every built-in tool only selects rows of this application's own database
# (list_task_health may also build the task registry of this process).
READS_LOGS = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, open_world_hint=False
)
