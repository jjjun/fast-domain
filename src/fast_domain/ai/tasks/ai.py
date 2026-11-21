"""Invoke tasks for the ai (MCP) feature."""

from __future__ import annotations

from fast_domain.cli.formatting import format_diagnostic_lines, should_use_color
from fast_domain.invoke import task


@task(
    help={
        "base-url": (
            "Also probe this server's metadata and challenge routes at BASE_URL, "
            "and check that BASE_URL forwards no other path"
        ),
        "local-url": (
            "URL of the server itself for the exposure check "
            "(default: http://127.0.0.1:<server_port>)"
        ),
        "mount": (
            "Diagnose the extra mount NAME of config.ai.mounts "
            "(default: the default mount at config.ai.mount_path)"
        ),
        "no-color": "Disable colored output",
        "strict": "Exit with status 1 when any check fails",
    },
)
def doctor(c, base_url=None, local_url=None, no_color=False, strict=False, mount=None):
    """Diagnose the MCP external IdP setup: config, IdP metadata and server routes."""
    del c
    # Imported here: the doctor pulls in the MCP HTTP wiring (mcp extra).
    from fast_domain.ai.ops import run_ai_doctor
    from fast_domain.config import config

    options = {"mount": mount} if mount else {}
    diagnostics = run_ai_doctor(
        config, base_url=base_url, local_url=local_url, **options
    )
    use_color = should_use_color(color=False if no_color else None)
    for line in format_diagnostic_lines(diagnostics, color=use_color):
        print(line)

    if strict and any(item.level == "fail" for item in diagnostics):
        raise SystemExit(1)
