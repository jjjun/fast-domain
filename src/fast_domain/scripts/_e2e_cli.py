"""Shared CLI scaffolding for the runtime E2E scripts."""

from __future__ import annotations

import argparse
import sys
from typing import Any, Callable, Iterable

import httpx

from fast_domain.config import config as fast_domain_config
from fast_domain.scripts._asset_e2e_client import CheckFailure


def add_common_e2e_arguments(
    parser: argparse.ArgumentParser,
    *,
    title_prefix: str,
    timeout_seconds: float,
) -> None:
    """Add the CLI options shared by the video and YouTube runtime E2E scripts."""
    default_port = fast_domain_config.server_port or "8110"
    parser.add_argument(
        "--base-url",
        default=f"http://localhost:{default_port}",
        help="fast-domain API base URL",
    )
    parser.add_argument(
        "--email",
        default=fast_domain_config.auth.default_admin_email,
        help="admin email for /auth/login",
    )
    parser.add_argument(
        "--password",
        default=fast_domain_config.auth.default_admin_password,
        help="admin password for /auth/login",
    )
    parser.add_argument(
        "--title-prefix",
        default=title_prefix,
        help="title prefix for temporary asset(s)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=timeout_seconds,
        help="HTTP timeout in seconds",
    )
    parser.add_argument(
        "--media-probe-bytes",
        type=int,
        default=4096,
        help="maximum bytes to read from each media endpoint",
    )
    parser.add_argument(
        "--skip-purge",
        action="store_true",
        help="stop after soft delete without running assets.purge",
    )
    parser.add_argument(
        "--keep-on-failure",
        action="store_true",
        help="leave created asset(s) untouched when a check fails",
    )


def parse_choice_list(raw: str, *, choices: Iterable[str], label: str) -> list[str]:
    """Parse a comma-separated choice list, expanding "all" and deduplicating."""
    valid = tuple(choices)
    values = [value.strip() for value in raw.split(",") if value.strip()]
    if not values:
        raise argparse.ArgumentTypeError(f"at least one {label} is required")

    expanded: list[str] = []
    for value in values:
        candidates = valid if value == "all" else (value,)
        for candidate in candidates:
            if candidate not in valid:
                choice_text = ", ".join((*valid, "all"))
                raise argparse.ArgumentTypeError(
                    f"invalid {label}: {candidate}; choices: {choice_text}"
                )
            if candidate not in expanded:
                expanded.append(candidate)
    return expanded


def run_e2e_main(
    run_check: Callable[[Any], None],
    config: Any,
    *,
    kept_message: str,
) -> int:
    """Run a script's `run_check` and translate failures into the shared exit codes."""
    try:
        run_check(config)
    except CheckFailure as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        if config.keep_on_failure:
            print(kept_message, file=sys.stderr)
        return 1
    except httpx.ConnectError as exc:
        print(
            f"ERROR: could not connect to {config.base_url}. "
            "Start the fast-domain API server first, or pass --base-url for the running server.",
            file=sys.stderr,
        )
        print(f"DETAIL: {exc}", file=sys.stderr)
        return 1
    except httpx.RequestError as exc:
        print(f"ERROR: HTTP request failed for {config.base_url}: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    return 0
