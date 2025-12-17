"""Authentication lifecycle management.

起動時にデフォルトユーザーを作成する機能を提供します。
"""

from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI


@asynccontextmanager
async def create_default_user_lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """起動時にデフォルトユーザーを作成するライフサイクルフック

    config.auth_create_default_user が True の場合、
    config で指定されたデフォルトユーザーを作成します。

    既にユーザーが存在する場合はスキップします。

    Usage:
        # config_hook.py
        config.enable_auth = True
        config.auth_create_default_user = True
        config.auth_default_user_email = "admin@localhost"
        config.auth_default_user_password = "admin123"

    Note:
        - パスワードは bcrypt でハッシュ化されます
        - 既存ユーザーの重複チェックを行います
        - エラー時はログに出力して継続します
    """
    from fast_domain.config import config

    # 認証が無効、または初期ユーザー作成が無効な場合はスキップ
    if not config.enable_auth or not config.auth_create_default_user:
        yield
        return

    try:
        # 動的インポート（認証が有効な場合のみ）
        from fast_domain.auth.models import User
        from passlib.context import CryptContext
        from repom.db import get_session

        session = get_session()
        pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

        # 既存ユーザーのチェック
        existing_user = (
            session.query(User)
            .filter_by(email=config.auth_default_user_email)
            .first()
        )

        if existing_user:
            print(f"ℹ️  Default user already exists: {config.auth_default_user_email}")
        else:
            # デフォルトユーザーを作成
            default_user = User(
                email=config.auth_default_user_email,
                hashed_password=pwd_context.hash(config.auth_default_user_password),
                role=config.auth_default_user_role,
                is_active=True,
                is_verified=True,
                is_superuser=(config.auth_default_user_role == "admin"),
            )
            session.add(default_user)
            session.commit()
            print(
                f"✅ Default user created: {config.auth_default_user_email} "
                f"(role: {config.auth_default_user_role})"
            )

    except Exception as e:
        # エラーが発生してもアプリは起動させる
        print(f"⚠️  Failed to create default user: {e}")

    yield
    # cleanup（特になし）
