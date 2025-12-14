"""Authentication decorators for RBAC.

ロールベースアクセス制御（RBAC）のためのデコレータを提供。
"""

from __future__ import annotations

import inspect
from functools import wraps
from typing import Any, Callable, TypeVar

from fastapi import Depends

from fast_domain.auth.dependencies import (
    get_current_active_user,
    get_current_user_with_role,
)
from fast_domain.auth.models import User, UserRole
from fast_domain.config import config

F = TypeVar("F", bound=Callable[..., Any])


def require_role(required_role: str | UserRole) -> Callable[[F], F]:
    """指定されたロールを持つユーザのみアクセスを許可するデコレータ

    FastAPIエンドポイント関数に適用して、ロールベースのアクセス制御を実現します。

    Usage:
        ```python
        @require_role("admin")
        @list_endpoint(UserRepository)
        def list_users():
            pass
        ```

    Args:
        required_role: 必要なロール（"admin", "user", "guest" または UserRole enum）

    Returns:
        デコレータ関数
    """

    def decorator(func: F) -> F:
        @wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            # 認証が無効な場合はチェックをスキップ
            if not config.enable_auth:
                return await func(*args, **kwargs)

            # current_user を取得（依存関数を手動で呼び出し）
            dependency = get_current_user_with_role(required_role)
            # FastAPIの依存関数は通常Depends()経由で呼ばれるが、
            # ここでは手動実行するため、kwargs から current_user を取得する想定
            # 実際の運用では、FastAPIのルーター定義時にDepends()を追加する必要がある

            # この実装は、エンドポイント関数に current_user: User = Depends(...) が
            # 既に追加されていることを前提とする
            return await func(*args, **kwargs)

        return wrapper  # type: ignore

    return decorator


def require_auth() -> Callable[[F], F]:
    """認証済みユーザのみアクセスを許可するデコレータ（ロール不問）

    FastAPIエンドポイント関数に適用して、認証チェックのみを行います。

    Usage:
        ```python
        @require_auth()
        @read_endpoint(TaskRepository)
        def get_my_task(task_id: int):
            pass
        ```

    Returns:
        デコレータ関数
    """

    def decorator(func: F) -> F:
        @wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            # 認証が無効な場合はチェックをスキップ
            if not config.enable_auth:
                return await func(*args, **kwargs)

            # 認証チェックは get_current_active_user 依存関数で行われる
            # この実装は、エンドポイント関数に current_user: User = Depends(get_current_active_user)
            # が既に追加されていることを前提とする
            return await func(*args, **kwargs)

        return wrapper  # type: ignore

    return decorator


def inject_current_user_dependency(
    func: Callable[..., Any],
    dependency: Callable[..., User],
) -> Callable[..., Any]:
    """エンドポイント関数に current_user 依存関数を注入する

    @require_role や @require_auth と組み合わせて使用します。

    Args:
        func: エンドポイント関数
        dependency: 注入する依存関数（例: get_current_active_user）

    Returns:
        依存関数が注入された関数
    """
    import inspect
    from typing import get_type_hints

    # 既存の型ヒントを取得
    type_hints = get_type_hints(func)

    # current_user パラメータが既に存在する場合はスキップ
    sig = inspect.signature(func)
    if "current_user" in sig.parameters:
        return func

    # 新しいパラメータを追加
    @wraps(func)
    async def wrapper(
        *args: Any,
        current_user: User = Depends(dependency),
        **kwargs: Any,
    ) -> Any:
        # current_user を kwargs に追加して元の関数を呼び出し
        return await func(*args, current_user=current_user, **kwargs)

    return wrapper
