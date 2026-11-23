"""State and helpers shared by the checks of ``ai.doctor``."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property
from typing import Any
from urllib.parse import urlsplit

import httpx

from fast_domain.ai.api.mounts import is_valid_mount_path
from fast_domain.ai.api.protected_resource import metadata_path, public_paths
from fast_domain.ai.config import McpExternalAuthConfig, McpMount
from fast_domain.auth.ops.doctor import Diagnostic


def mount_mcp_path(external_auth: McpExternalAuthConfig, mount: McpMount | None) -> str:
    """MCP path of a mount: its own ``path``, or the path of ``resource`` (default mount)."""
    if mount is not None and is_valid_mount_path(mount.path):
        return mount.path.rstrip("/")
    return public_paths(external_auth)[0]


@dataclass
class DoctorRun:
    """What one run of the doctor checks, and the diagnostics it has collected.

    ``mount`` is the extra mount being checked (``None`` for the default mount)
    and ``external_auth`` is the bundle of that mount. ``base_url`` and
    ``local_url`` are the arguments of ``run_ai_doctor`` of the same names.
    ``mcp_path`` and ``public_list`` need a present and valid bundle: read them
    only after ``check_external_auth`` accepted it.
    """

    config: Any
    external_auth: McpExternalAuthConfig | None
    mount: McpMount | None = None
    base_url: str | None = None
    local_url: str | None = None
    diagnostics: list[Diagnostic] = field(default_factory=list)

    def add(self, level: str, name: str, message: str) -> None:
        self.diagnostics.append(Diagnostic(level=level, name=name, message=message))

    @cached_property
    def mcp_path(self) -> str:
        return mount_mcp_path(self.external_auth, self.mount)

    @cached_property
    def public_list(self) -> list[str]:
        """Paths a forwarder in front of the checked mount may pass.

        The MCP path and the metadata path of the checked mount come first, then
        those of every other mount (the default mount included) whose ``resource``
        has the same origin: one forwarder in front of that origin serves them all.
        """
        origin = url_origin(self.external_auth.resource)
        paths = [self.mcp_path, metadata_path(self.external_auth)]
        candidates = [(self.config.ai.external_auth, None)]
        candidates += [
            (mount.external_auth, mount)
            for mount in self.config.ai.mounts
            if isinstance(mount, McpMount)
        ]
        for other_auth, other_mount in candidates:
            if other_auth is self.external_auth or not isinstance(
                other_auth, McpExternalAuthConfig
            ):
                continue
            if not isinstance(other_auth.resource, str):
                continue
            try:
                other_origin = url_origin(other_auth.resource)
            except ValueError:
                continue
            other_path = mount_mcp_path(other_auth, other_mount)
            if other_origin == origin and other_path.strip("/"):
                paths += [other_path, metadata_path(other_auth)]
        return list(dict.fromkeys(paths))


def url_origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}".lower()


def is_http_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False


def join_paths(paths: list[str]) -> str:
    """``a and b``, or ``a, b and c`` for more paths."""
    return f"{', '.join(paths[:-1])} and {paths[-1]}"


def get_json_object(client: httpx.Client, url: str) -> tuple[dict | None, str]:
    """GET ``url`` and return ``(document, note)``; ``document`` is ``None`` on failure."""
    try:
        response = client.get(url)
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        return None, type(exc).__name__
    if response.status_code != 200:
        return None, f"HTTP {response.status_code}"
    try:
        payload = response.json()
    except ValueError:
        return None, "not JSON"
    if not isinstance(payload, dict):
        return None, "not a JSON object"
    return payload, "ok"
