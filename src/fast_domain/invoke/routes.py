"""Task logging endpoints."""
from fastapi import APIRouter, Depends, HTTPException, status
from typing import List
from repom import build_order_by_query_depends

from fast_domain.auth.dependencies import get_current_user_with_role
from fast_domain.decorators import list_endpoint, read_endpoint
from fast_domain.dependencies import (
    pagination_params,
)
from fast_domain.invoke.repository import TaskLogFilterParams, TaskLogRepository
from fast_domain.invoke.schemas import (
    TaskLogResponse,
    TaskMetadataResponse,
    TaskExecutionRequest,
    TaskExecutionResponse,
)
from fast_domain.invoke.service import (
    get_api_enabled_tasks,
    execute_invoke_task,
    TaskNotFoundError,
    TaskNotApiEnabledError,
)
from fast_domain.schemas import GenericItemResponse, GenericListResponse


def create_task_router() -> APIRouter:
    """タスクログルーターの作成"""
    router = APIRouter(
        tags=["Tasks"],
        dependencies=[Depends(get_current_user_with_role("admin"))],
    )

    # ==========================================
    # API 実行可能タスク一覧
    # ==========================================

    @router.get("/tasks", response_model=List[TaskMetadataResponse])
    def list_invoke_tasks():
        """
        API 経由で実行可能な invoke タスク一覧を取得

        @task(api_enabled=True) が指定されたタスクのみ返されます。

        Returns:
            API 実行可能なタスク一覧
        """
        tasks = get_api_enabled_tasks()
        return [task.to_dict() for task in tasks]

    # ==========================================
    # タスク実行
    # ==========================================

    @router.post(
        "/tasks/{task_name}/run",
        response_model=TaskExecutionResponse,
        status_code=status.HTTP_200_OK,
    )
    def run_invoke_task(task_name: str, request: TaskExecutionRequest):
        """
        API 経由でタスクを実行

        指定されたタスクを実行します。
        @task(api_enabled=True) が指定されたタスクのみ実行可能です。

        **Path Parameters:**
        - **task_name**: タスク名（例: 'backup'、'repom.migrate'）

        **Request Body:**
        - **parameters**: タスクに渡すパラメータ（JSON オブジェクト、オプション）

        **Response:**
        - **status**: 実行ステータス（'success' または 'error'）
        - **stdout**: 標準出力キャプチャ
        - **stderr**: 標準エラーキャプチャ
        - **task_log_id**: TaskLog ID（track=True の場合のみ設定）

        **Errors:**
        - **404**: タスクが見つからない
        - **403**: タスクが API 実行未対応
        - **500**: タスク実行エラー
        """
        try:
            # タスク実行
            result = execute_invoke_task(task_name, **(request.parameters or {}))
            return result.to_dict()

        except TaskNotFoundError as e:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Task '{task_name}' not found",
            )

        except TaskNotApiEnabledError as e:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Task '{task_name}' is not API-enabled",
            )

        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Task execution failed: {str(e)}",
            )

    # ==========================================
    # タスクログルーター（既存）
    # ==========================================

    task_logs_router = APIRouter(prefix="/tasks/logs")

    # ==========================================
    # リスト取得（デコレータで0コード実装）
    # ==========================================

    @task_logs_router.get("", response_model=GenericListResponse[TaskLogResponse])
    @list_endpoint(TaskLogRepository, include_count=True)
    def list_task_logs(
        pagination: dict = Depends(pagination_params),
        order_params: dict = Depends(build_order_by_query_depends(TaskLogRepository)),
        filter_params: TaskLogFilterParams = Depends(TaskLogFilterParams.as_query_depends()),
    ):
        """
        タスクログ一覧を取得

        **ページネーション:**
        - **offset**: 開始位置（デフォルト: 0）
        - **limit**: 取得件数（デフォルト: 10）
        - **order_by**: ソート順（デフォルト: "id:desc"）

        **フィルタ:**
        - **task_name**: タスク名で部分一致検索
        - **is_running**: 実行中フラグ
        - **error_only**: エラーログのみ
        - **exclude_task_names**: 除外するタスク名リスト
        """
        pass

    # ==========================================
    # 単一取得（デコレータで0コード実装）
    # ==========================================

    @task_logs_router.get("/{log_id}", response_model=GenericItemResponse[TaskLogResponse])
    @read_endpoint(TaskLogRepository, lookup_field="id")
    def get_task_log(log_id: int):
        """
        タスクログ詳細を取得

        - **log_id**: ログID
        """
        pass

    router.include_router(task_logs_router)

    return router


# デフォルトルーター
router = create_task_router()
