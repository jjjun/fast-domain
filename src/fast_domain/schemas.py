"""Response models and shared dependencies for FastAPI endpoints."""

from __future__ import annotations

from typing import Any, Dict, Generic, List, Literal, Optional, TypeVar

from pydantic import BaseModel, Field
from typing_extensions import TypeVar as TypeVarWithDefault

T = TypeVar('T')
K = TypeVar('K')
R = TypeVarWithDefault("R", default=Any)

# =============================================================================
# CRUD Response Models
# =============================================================================


class GenericListResponse(BaseModel, Generic[T]):
    """Type-safe response for list endpoints."""
    items: List[T]
    total: int | None = None


class GenericItemResponse(BaseModel, Generic[T]):
    """Type-safe response for single item retrieval."""
    item: T


class GenericCreateResponse(BaseModel, Generic[T]):
    """Type-safe response for create endpoints."""
    item: T


class GenericUpdateResponse(BaseModel, Generic[T]):
    """Type-safe response for update endpoints."""
    item: T


class GenericDeleteResponse(BaseModel, Generic[T]):
    """Type-safe response for delete endpoints."""
    item: T
    success: bool
    message: str


# =============================================================================
# Specialized Response Models
# =============================================================================


class AsyncOperationResponse(BaseModel):
    """
    非同期処理のレスポンス（ジョブ実行完了後）

    使用例:
    - POST /voice_generation_jobs/{job_id}/execute
    - POST /voice_generation_jobs/{job_id}/retry
    - POST /batch_process
    """
    success: bool = Field(..., description="処理が成功したか")
    message: str = Field(..., description="結果メッセージ")
    item: Dict[str, Any] = Field(..., description="処理結果データ")
    execution_time: Optional[float] = Field(None, description="実行時間（秒）")


class GenericAsyncOperationResponse(BaseModel, Generic[T]):
    """Type-safe async operation response."""
    success: bool = Field(..., description="処理が成功したか")
    message: str = Field(..., description="結果メッセージ")
    item: T = Field(..., description="処理結果データ")
    execution_time: Optional[float] = Field(None, description="実行時間（秒）")


class BatchOperationResponse(BaseModel):
    """
    複数アイテムの一括処理レスポンス

    使用例:
    - POST /voice_script_scenes/{scene_id}/lines_with_text (複数Line作成)
    - POST /voice_script_scenes/{scene_id}/generate_voices (複数ジョブ作成)
    - DELETE /voice_presets/bulk_delete

    Note: total以外のフィールドは段階的実装のためOptional
    """
    total: int = Field(..., description="処理対象の総数")
    succeeded: Optional[int] = Field(None, description="成功した件数")
    failed: Optional[int] = Field(None, description="失敗した件数")
    items: List[Dict[str, Any]] = Field(default_factory=list, description="処理結果の詳細")
    errors: List[Dict[str, Any]] = Field(default_factory=list, description="エラー詳細")


class GenericBatchOperationResponse(BaseModel, Generic[T]):
    """Type-safe batch operation response."""
    total: int = Field(..., description="処理対象の総数")
    succeeded: Optional[int] = Field(None, description="成功した件数")
    failed: Optional[int] = Field(None, description="失敗した件数")
    items: List[T] = Field(default_factory=list, description="処理結果の詳細")
    errors: List[Dict[str, Any]] = Field(default_factory=list, description="エラー詳細")


class BulkOutcome(BaseModel, Generic[K, R]):
    """Outcome for one key; consumers can narrow code with their own Literal."""

    key: K
    status: Literal["ok", "unchanged", "error"]
    code: str | None = None
    message: Optional[str] = None
    row: R | None = None


class BulkResponse(BaseModel, Generic[K, R]):
    """Per-key outcomes and their summary counts for route responses."""

    results: List[BulkOutcome[K, R]]
    ok: int
    unchanged: int
    errors: int

    @classmethod
    def from_outcomes(cls, outcomes: List[BulkOutcome[K]]) -> "BulkResponse[K]":
        return cls(
            results=outcomes,
            ok=sum(outcome.status == "ok" for outcome in outcomes),
            unchanged=sum(outcome.status == "unchanged" for outcome in outcomes),
            errors=sum(outcome.status == "error" for outcome in outcomes),
        )


class ActionResponse(BaseModel):
    """
    特定のアクションを実行した結果（データの状態変更）

    使用例:
    - POST /voice_presets/{preset_id}/set_default
    - PATCH /voice_scripts/{script_id}/reorder_scenes
    - POST /voice_script_lines/{line_id}/publish
    """
    success: bool = Field(..., description="アクションが成功したか")
    message: str = Field(..., description="結果メッセージ")
    item: Dict[str, Any] = Field(..., description="更新後のアイテム")
    action: Optional[str] = Field(None, description="実行されたアクション名（複数アクション対応時）")


class GenericActionResponse(BaseModel, Generic[T]):
    """Type-safe action response."""
    success: bool = Field(..., description="アクションが成功したか")
    message: str = Field(..., description="結果メッセージ")
    item: T = Field(..., description="更新後のアイテム")
    action: Optional[str] = Field(None, description="実行されたアクション名（複数アクション対応時）")


class AggregationResponse(BaseModel):
    """
    統計情報や集計結果のレスポンス

    使用例:
    - GET /voice_scripts/{script_id}/statistics
    - GET /dashboard/summary
    - GET /voice_generation_jobs/stats

    Note: 段階的実装のため全フィールドOptional可
    """
    summary: Optional[Dict[str, Any]] = Field(None, description="サマリー情報")
    metrics: Optional[Dict[str, Any]] = Field(None, description="メトリクス情報")
    period: Optional[str] = Field(None, description="集計期間")


class StatusResponse(BaseModel):
    """
    処理状態の確認レスポンス（ポーリング用）

    使用例:
    - GET /voice_generation_jobs/{job_id}
    - GET /voice_script_scenes/{scene_id}/jobs
    - GET /batch_process/{batch_id}/status
    """
    status: str = Field(..., description="現在の状態")
    progress: Optional[float] = Field(None, ge=0, le=1, description="進捗率 (0.0〜1.0)")
    message: Optional[str] = Field(None, description="状態メッセージ")
    details: Dict[str, Any] = Field(default_factory=dict, description="ステータス詳細情報")


__all__ = [
    # CRUD Response Models
    "GenericListResponse",
    "GenericItemResponse",
    "GenericCreateResponse",
    "GenericUpdateResponse",
    "GenericDeleteResponse",
    # Specialized Response Models
    "AsyncOperationResponse",
    "GenericAsyncOperationResponse",
    "BatchOperationResponse",
    "GenericBatchOperationResponse",
    "BulkOutcome",
    "BulkResponse",
    "ActionResponse",
    "GenericActionResponse",
    "AggregationResponse",
    "StatusResponse",
]
