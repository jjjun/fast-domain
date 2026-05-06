"""Authentication and authorization module for fast-domain.

FastAPI Users統合によるユーザ管理とロールベースアクセス制御（RBAC）を提供します。

Usage:
    循環インポートを避けるため、直接インポートを使用してください。

    # 設定
    from fast_domain.auth.config import AuthConfig

    # モデル
    from fast_domain.auth.models import User, UserRole

    # スキーマ
    from fast_domain.auth.schemas import (
        AdminUserCreate,
        AdminUserUpdate,
        ManagedUserRead,
        ProfileUpdateRequest,
        PublicUserCreate,
    )

    # デコレータ
    from fast_domain.auth.decorators import require_role

    # 依存関数
    from fast_domain.auth.dependencies import (
        get_current_active_user,
        get_current_user_with_role,
        get_optional_user,
        require_admin,
    )

Example:
    # config_hook.py
    def hook_config(config):
        config.auth.enable = True
        config.auth.secret_key = os.getenv("SECRET_KEY")
        return config

    # routes/admin.py
    from fast_domain.auth.dependencies import require_admin
    from fast_domain.endpoints import list_endpoint

    @list_endpoint(UserRepository)
    def list_users(current_user = Depends(require_admin)):
        pass
"""

# 循環インポートを避けるため、このファイルではインポートを行いません。
# 各モジュールを直接インポートしてください。
