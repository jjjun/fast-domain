from __future__ import annotations

from fast_domain.arq.worker_definitions import (
    ArqCoroutine,
    CronDefinition,
    JobDefinition,
    SecondsTimedelta,
)


class WorkerRegistry:
    def __init__(self) -> None:
        self._jobs: list[JobDefinition] = []
        self._cron_jobs: list[CronDefinition] = []
        self._registered_names: dict[str, ArqCoroutine] = {}

    @property
    def jobs(self) -> list[JobDefinition]:
        return list(self._jobs)

    @property
    def cron_jobs(self) -> list[CronDefinition]:
        return list(self._cron_jobs)

    def job(
        self,
        func: ArqCoroutine,
        *,
        name: str | None = None,
        timeout: SecondsTimedelta | None = None,
        max_tries: int | None = None,
        scheduled_origin: bool = False,
        invoke_task_name: str | None = None,
    ) -> None:
        resolved_name = name or func.__name__
        self._ensure_name_available(resolved_name, func)
        self._jobs.append(
            JobDefinition(
                func=func,
                name=resolved_name,
                timeout=timeout,
                max_tries=max_tries,
                scheduled_origin=scheduled_origin,
                invoke_task_name=invoke_task_name,
            )
        )

    def cron(
        self,
        func: ArqCoroutine,
        *,
        name: str | None = None,
        hour: int | set[int] | None = None,
        minute: int | set[int] | None = None,
        timeout: SecondsTimedelta | None = None,
        max_tries: int | None = None,
        invoke_task_name: str | None = None,
    ) -> None:
        resolved_name = name or func.__name__
        self._ensure_name_available(resolved_name, func)
        self._cron_jobs.append(
            CronDefinition(
                func=func,
                name=resolved_name,
                hour=hour,
                minute=minute,
                timeout=timeout,
                max_tries=max_tries,
                invoke_task_name=invoke_task_name,
            )
        )

    def _ensure_name_available(self, name: str, func: ArqCoroutine) -> None:
        registered = self._registered_names.get(name)
        if registered is not None and registered is not func:
            raise ValueError(f"Arq job name '{name}' is already registered")
        self._registered_names[name] = func
