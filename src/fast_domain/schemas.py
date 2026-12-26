"""Response models and shared dependencies for FastAPI endpoints."""

from __future__ import annotations

from typing import Any, Generic, List, Literal, Optional, TypeVar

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


class GenericActionResponse(BaseModel, Generic[T]):
    """Type-safe action response."""
    success: bool = Field(..., description="アクションが成功したか")
    message: str = Field(..., description="結果メッセージ")
    item: T = Field(..., description="更新後のアイテム")
    action: Optional[str] = Field(None, description="実行されたアクション名（複数アクション対応時）")


__all__ = [
    # CRUD Response Models
    "GenericListResponse",
    "GenericItemResponse",
    "GenericCreateResponse",
    "GenericUpdateResponse",
    "GenericDeleteResponse",
    # Specialized Response Models
    "BulkOutcome",
    "BulkResponse",
    "GenericActionResponse",
]
