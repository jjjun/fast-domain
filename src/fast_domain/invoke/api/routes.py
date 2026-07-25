"""Task logging endpoints."""

import asyncio
from typing import List, Union

from basekit.logging import get_logger
from fastapi import APIRouter, Depends, HTTPException, Query, status
from repom import build_order_by_query_depends

from fast_domain.auth.dependencies import get_current_user_with_role
from fast_domain.config import config
from fast_domain.dependencies import pagination_params
from fast_domain.endpoints import list_endpoint, read_endpoint
from fast_domain.invoke.execution_parameters import (
    InvalidTaskExecutionParametersError,
)
from fast_domain.invoke.health import (
    DEFAULT_HEALTH_WINDOW_COUNT,
    DEFAULT_HEALTH_WINDOW_HOURS,
    MAX_HEALTH_WINDOW_COUNT,
    get_task_health_payload,
)
from fast_domain.invoke.manager import TaskAlreadyRunningError
from fast_domain.invoke.registry import TaskRegistryNotReadyError
from fast_domain.invoke.repository import TaskLogFilterParams, TaskLogRepository
from fast_domain.invoke.schemas import (
    TaskEnqueueResponse,
    TaskExecutionRequest,
    TaskExecutionResponse,
    TaskHealthResponse,
    TaskLogResponse,
    TaskMetadataResponse,
)
from fast_domain.invoke.service import (
    SyncTaskConcurrencyLimitError,
    TaskNotApiEnabledError,
    TaskNotFoundError,
    enqueue_invoke_task,
    execute_invoke_task_in_subprocess,
    get_api_enabled_task_payloads,
)
from fast_domain.schemas import GenericItemResponse, GenericListResponse

logger = get_logger(
    __name__.removeprefix("fast_domain."),
    logger_name="fast_domain",
    log_file_path=config.log_file_path,
    sqlalchemy_echo=getattr(config, "enable_sqlalchemy_echo", False),
    sqlalchemy_echo_level=getattr(config, "sqlalchemy_echo_level", "INFO"),
)


def _is_arq_available() -> bool:
    """Check if arq feature is enabled at runtime."""
    try:
        return bool(getattr(config.arq, "enable", False))
    except Exception:
        return False


def create_task_router() -> APIRouter:
    """Create the invoke task API router."""
    router = APIRouter(
        tags=["Tasks"],
        dependencies=[Depends(get_current_user_with_role("admin"))],
    )

    @router.get("/tasks", response_model=List[TaskMetadataResponse])
    def list_invoke_tasks(
        include_running: bool = Query(
            True,
            description="When false, skip running-state check based on TaskLog and process probes.",
        ),
    ):
        try:
            return get_api_enabled_task_payloads(include_running=include_running)
        except TaskRegistryNotReadyError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            )

    @router.get("/tasks/health", response_model=GenericListResponse[TaskHealthResponse])
    def list_task_health(
        task_name: str | None = Query(
            None,
            description="Substring match on task name.",
        ),
        only_anomalies: bool = Query(
            False,
            description="When true, return only tasks with anomaly flags.",
        ),
        window_hours: float | None = Query(
            DEFAULT_HEALTH_WINDOW_HOURS,
            ge=0,
            description=(
                "Only scan logs created within the last N hours; zero disables "
                "the time cutoff."
            ),
        ),
        window_count: int = Query(
            DEFAULT_HEALTH_WINDOW_COUNT,
            ge=1,
            le=MAX_HEALTH_WINDOW_COUNT,
            description="Maximum recent logs to scan per task.",
        ),
    ):
        try:
            return get_task_health_payload(
                task_name=task_name,
                only_anomalies=only_anomalies,
                window_hours=window_hours,
                window_count=window_count,
            )
        except TaskRegistryNotReadyError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            )

    @router.post(
        "/tasks/{task_name}/run",
        response_model=Union[TaskExecutionResponse, TaskEnqueueResponse],
        status_code=status.HTTP_200_OK,
    )
    async def run_invoke_task(
        task_name: str,
        request: TaskExecutionRequest,
        mode: str = Query(
            "async",
            description="Execution mode: 'async' enqueues to arq worker (default), 'sync' blocks until complete.",
            pattern="^(async|sync)$",
        ),
    ):
        try:
            if mode == "sync" or not _is_arq_available():
                result = await execute_invoke_task_in_subprocess(
                    task_name,
                    **(request.parameters or {}),
                )
                return result.to_dict()
            else:
                result = await enqueue_invoke_task(
                    task_name, **(request.parameters or {})
                )
                return result
        except TaskRegistryNotReadyError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            )
        except TaskNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Task '{task_name}' not found",
            )
        except TaskNotApiEnabledError:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Task '{task_name}' is not API-enabled",
            )
        except InvalidTaskExecutionParametersError as exc:
            raise HTTPException(
                status_code=422,
                detail=str(exc),
            )
        except TaskAlreadyRunningError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            )
        except SyncTaskConcurrencyLimitError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=str(exc),
            )
        except asyncio.TimeoutError:
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail=(
                    "Synchronous task execution timed out after "
                    f"{config.tasks.sync_timeout_seconds:g} seconds"
                ),
            )
        except Exception:
            logger.exception("Task execution failed for task_name=%s", task_name)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Task execution failed",
            )

    task_logs_router = APIRouter(prefix="/tasks/logs")

    @task_logs_router.get("", response_model=GenericListResponse[TaskLogResponse])
    @list_endpoint(TaskLogRepository, include_count=True)
    def list_task_logs(
        pagination: dict = Depends(pagination_params),
        order_params: dict = Depends(build_order_by_query_depends(TaskLogRepository)),
        filter_params: TaskLogFilterParams = Depends(TaskLogFilterParams.as_query_depends()),
        include_count: bool = Query(
            True,
            description="When false, skip total count query for faster list retrieval.",
        ),
    ):
        pass

    @task_logs_router.get("/{log_id}", response_model=GenericItemResponse[TaskLogResponse])
    @read_endpoint(TaskLogRepository, lookup_field="id")
    def get_task_log(log_id: int):
        pass

    router.include_router(task_logs_router)

    return router


router = create_task_router()
