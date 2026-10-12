"""Wall-clock budgets for guarded outbound requests."""

from __future__ import annotations

import time

import httpx


class ExternalFetchDeadline:
    """Track one wall-clock budget across an external fetch and its redirects."""

    def __init__(self, timeout_seconds: float):
        if timeout_seconds <= 0:
            raise ValueError("external fetch deadline must be greater than zero")
        self.timeout_seconds = float(timeout_seconds)
        self.expires_at = time.monotonic() + self.timeout_seconds

    @property
    def remaining_seconds(self) -> float:
        return min(
            self.timeout_seconds,
            max(0.0, self.expires_at - time.monotonic()),
        )

    def check(self) -> None:
        if self.remaining_seconds <= 0:
            raise httpx.TimeoutException(
                f"external fetch exceeded its {self.timeout_seconds:g} second deadline"
            )

    def httpx_timeout(self, operation_timeout_seconds: float) -> httpx.Timeout:
        self.check()
        timeout = min(float(operation_timeout_seconds), self.remaining_seconds)
        return httpx.Timeout(
            connect=timeout,
            read=timeout,
            write=timeout,
            pool=timeout,
        )

    def requests_timeout(self, operation_timeout_seconds: float) -> tuple[float, float]:
        self.check()
        timeout = min(float(operation_timeout_seconds), self.remaining_seconds)
        return timeout, timeout
