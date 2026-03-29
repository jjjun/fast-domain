from __future__ import annotations

from fast_domain.arq.invoke_bridge import register_invoke_task_crons


def register_arq(registry) -> None:
    register_invoke_task_crons(registry, package_names=["fast_domain.invoke.tasks"])
