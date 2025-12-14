"""Authentication and authorization module for fast-domain.

FastAPI Users統合によるユーザ管理とロールベースアクセス制御（RBAC）を提供します。

Usage:
    # config_hook.py
    def hook_config(config):
        config.enable_auth = True
        config.auth_secret_key = os.getenv("SECRET_KEY")
        return config

    # routes/admin.py
    from fast_domain.auth.decorators import require_role
    from fast_domain.decorators import list_endpoint

    @require_role("admin")
    @list_endpoint(UserRepository)
    def list_users():
        pass
"""

from fast_domain.auth.decorators import require_auth, require_role
from fast_domain.auth.models import User, UserRole
from fast_domain.auth.schemas import UserCreate, UserRead, UserUpdate

__all__ = [
    "User",
    "UserRole",
    "UserRead",
    "UserCreate",
    "UserUpdate",
    "require_role",
    "require_auth",
]
