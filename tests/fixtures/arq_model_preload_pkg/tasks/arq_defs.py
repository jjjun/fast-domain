from __future__ import annotations


async def sample_job(ctx):
    return {"status": "ok"}


def register_arq(registry) -> None:
    registry.job(sample_job)
