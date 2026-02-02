"""Authentication and authorization module for fast-domain.

FastAPI Users統合によるユーザ管理とロールベースアクセス制御（RBAC）を提供します。

Usage:
    循環インポートを避けるため、直接インポートを使用してください。

    # 設定
    from fast_domain.auth.config import AuthConfig
    
    # モデル
    from fast_domain.auth.models import User, UserRole
    
    # スキーマ
    from fast_domain.auth.schemas import UserCreate, UserRead, UserUpdate
    
    # デコレータ
    from fast_domain.auth.decorators import require_role, require_auth
    
    # 依存関数
    from fast_domain.auth.dependencies import (
        get_current_active_user,
        get_optional_user,
    )

Example:
    # config_hook.py
    def hook_config(config):
        config.auth.enable = True
        config.auth.secret_key = os.getenv("SECRET_KEY")
        return config

    # routes/admin.py
    from fast_domain.auth.decorators import require_role
    from fast_domain.decorators import list_endpoint

    @require_role("admin")
    @list_endpoint(UserRepository)
    def list_users():
        pass
"""

# 循環インポートを避けるため、このファイルではインポートを行いません。
# 各モジュールを直接インポートしてください。
