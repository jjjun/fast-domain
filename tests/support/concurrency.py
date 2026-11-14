"""Helpers for tests that hold concurrent requests inside a stubbed verifier."""

import asyncio


class InFlightGate:
    """Hold admitted attempts in a stub verifier until every attempt has settled.

    An attempt settles when it enters the stub verifier or ends without
    reaching it (rejected by the limiter). The held attempts are released only
    after all ``total`` attempts have settled, so every request is in flight
    before any outcome is recorded and no wall-clock timing is involved.
    """

    def __init__(self, total: int) -> None:
        self._total = total
        self._settled = 0
        self._released = asyncio.Event()
        self.verifier_calls = 0

    def settle(self) -> None:
        """Mark one attempt as having ended without reaching the verifier."""
        self._settled += 1
        if self._settled >= self._total:
            self._released.set()

    async def verify(self) -> None:
        """Stand in for password verification: count the call and wait."""
        self.verifier_calls += 1
        self.settle()
        await self._released.wait()
