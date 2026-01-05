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
