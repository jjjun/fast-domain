"""Shared helpers for strict feature discovery."""

from __future__ import annotations

import logging
from collections.abc import Iterable

from basekit.discovery import (
    DiscoveryError,
    DiscoveryFailure,
    normalize_paths,
    validate_package_security,
)


class DiscoveryStrictError(RuntimeError):
    """Raised when strict discovery finds one or more failures."""

    def __init__(self, failures: Iterable[DiscoveryFailure]) -> None:
        self.failures = tuple(failures)
        details = "; ".join(
            f"{failure.target_type} '{failure.target}' failed with "
            f"{failure.exception_type}: {failure.message}"
            for failure in self.failures
        )
        super().__init__(
            f"Discovery failed with {len(self.failures)} error(s): {details}"
        )


def raise_discovery_failures(failures: Iterable[DiscoveryFailure]) -> None:
    """Raise one error containing each structured discovery failure."""
    failure_list = tuple(failures)
    if failure_list:
        raise DiscoveryStrictError(failure_list)


def split_prefix_violations(
    package_names: str | list[str] | None,
    allowed_prefixes: set[str] | None,
) -> tuple[list[str], list[DiscoveryFailure]]:
    """Separate packages outside ``allowed_prefixes`` from importable ones.

    basekit raises ValueError for a package outside the allowed prefixes instead
    of recording a DiscoveryFailure, which aborts the whole discovery call. Run
    this first so a violation becomes one more structured failure and the
    remaining packages are still imported. Like basekit, an empty
    ``allowed_prefixes`` disables the check.
    """
    importable: list[str] = []
    failures: list[DiscoveryFailure] = []
    for package_name in normalize_paths(package_names):
        try:
            if allowed_prefixes:
                validate_package_security(package_name, allowed_prefixes, strict=True)
        except ValueError as exc:
            failures.append(
                DiscoveryFailure(
                    target=package_name,
                    target_type="package",
                    exception_type=type(exc).__name__,
                    message=str(exc),
                )
            )
            continue
        importable.append(package_name)
    return importable, failures


def load_models_for_discovery(
    *,
    context: str,
    logger: logging.Logger,
) -> list[DiscoveryFailure]:
    """Load repom models and return failures when strict discovery is enabled."""
    from fast_domain.config import config

    try:
        from repom.utility import load_models
    except ImportError:
        logger.debug("repom not available, skipping model loading")
        return []

    try:
        result = load_models(context=context)
        failures = list(result) if isinstance(result, (list, tuple)) else []
    except DiscoveryError as exc:
        failures = list(exc.failures)
    except Exception as exc:
        failures = [
            DiscoveryFailure(
                target="repom.utility.load_models",
                target_type="module",
                exception_type=type(exc).__name__,
                message=str(exc),
            )
        ]

    if not failures:
        logger.debug("Models loaded for %s", context)
        return []
    if config.discovery_strict:
        return list(failures)

    logger.warning(
        "Failed to load models for %s: %s",
        context,
        DiscoveryStrictError(failures),
    )
    return []
