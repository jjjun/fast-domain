"""Task logging endpoints."""
from fastapi import APIRouter, Depends

from fast_domain.decorators import list_endpoint, read_endpoint
from fast_domain.dependencies import (
    order_by_params,
    pagination_params,
)
from fast_domain.invoke.repository import TaskLogFilterParams, TaskLogRepository
from fast_domain.invoke.schemas import TaskLogResponse
from fast_domain.schemas import GenericItemResponse, GenericListResponse


def create_task_router() -> APIRouter:
    """タスクログルーターの作成"""
    router = APIRouter(prefix="/task-logs", tags=["Task Logs"])

    # ==========================================
    # リスト取得（デコレータで0コード実装）
    # ==========================================

    @router.get("", response_model=GenericListResponse[TaskLogResponse])
    @list_endpoint(TaskLogRepository, default_order_by="id:desc", include_count=True)
    def list_task_logs(
        pagination: dict = Depends(pagination_params),
        order_params: dict = Depends(order_by_params),
        filter_params: TaskLogFilterParams = Depends(),
    ):
        """
        タスクログ一覧を取得

        - **skip**: スキップ数（デフォルト: 0）
        - **limit**: 取得件数（デフォルト: 100）
        - **order_by**: ソート順（デフォルト: "id:desc"）
        - **task_name**: タスク名フィルタ
        - **is_running**: 実行中フラグフィルタ
        - **error_type**: エラータイプフィルタ
        """
        pass

    # ==========================================
    # 単一取得（デコレータで0コード実装）
    # ==========================================

    @router.get("/{log_id}", response_model=GenericItemResponse[TaskLogResponse])
    @read_endpoint(TaskLogRepository, lookup_field="id")
    def get_task_log(log_id: int):
        """
        タスクログ詳細を取得

        - **log_id**: ログID
        """
        pass

    return router


# デフォルトルーター
router = create_task_router()
