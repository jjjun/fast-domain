"""Task logging endpoints."""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from repom import build_order_by_query_depends

from fast_domain.auth.dependencies import get_current_user_with_role
from fast_domain.decorators import list_endpoint, read_endpoint
from fast_domain.dependencies import pagination_params
from fast_domain.invoke.repository import TaskLogFilterParams, TaskLogRepository
from fast_domain.invoke.schemas import (
    TaskExecutionRequest,
    TaskExecutionResponse,
    TaskLogResponse,
    TaskMetadataResponse,
)
from fast_domain.invoke.registry import TaskRegistryNotReadyError
from fast_domain.invoke.service import (
    TaskNotApiEnabledError,
    TaskNotFoundError,
    execute_invoke_task,
    get_api_enabled_tasks,
)
from fast_domain.schemas import GenericItemResponse, GenericListResponse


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
            tasks = get_api_enabled_tasks(include_running=include_running)
            return [task.to_dict() for task in tasks]
        except TaskRegistryNotReadyError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            )

    @router.post(
        "/tasks/{task_name}/run",
        response_model=TaskExecutionResponse,
        status_code=status.HTTP_200_OK,
    )
    def run_invoke_task(task_name: str, request: TaskExecutionRequest):
        try:
            result = execute_invoke_task(task_name, **(request.parameters or {}))
            return result.to_dict()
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
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Task execution failed: {str(exc)}",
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
