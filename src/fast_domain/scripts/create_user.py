"""ユーザー作成コマンド

Poetry Scripts として使用する CLI コマンドを提供します。

Usage:
    poetry run create-admin

Note:
    設定は config.auth.default_admin_* から読み込まれます。
    環境変数を使いたい場合は config_hook.py 内で管理してください。
"""

from typing import Optional


def create_admin_user(
    email: str = "admin@localhost",
    password: str = "admin123",
    role: str = "admin",
    is_superuser: bool = True,
    session=None,
) -> None:
    """管理者ユーザーを作成

    Args:
        email: メールアドレス
        password: パスワード（プレーンテキスト、自動的にハッシュ化される）
        role: ユーザーロール
        is_superuser: スーパーユーザーフラグ
        session: DBセッション（Noneの場合は新規作成、テスト用）

    Raises:
        ValueError: ユーザーが既に存在する場合
        RuntimeError: 認証が無効な場合
    """
    from fast_domain.config import config
    from fast_domain.auth.models import User
    from passlib.context import CryptContext

    # 認証チェック
    if not config.auth.enable:
        raise RuntimeError(
            "Authentication is not enabled. "
            "Set config.auth.enable = True in your config_hook."
        )

    # パスワードハッシュ化（config から scheme を読み取り）
    pwd_context = CryptContext(schemes=[config.auth.password_hash_scheme], deprecated="auto")
    hashed_password = pwd_context.hash(password)

    # DB Session 取得（repom の get_session を使用）
    from repom.db import get_session
    if session is None:
        session = get_session()
        should_close = True
    else:
        should_close = False

    try:
        # 既存ユーザーチェック
        existing_user = session.query(User).filter(User.email == email).first()

        if existing_user:
            raise ValueError(f"User with email '{email}' already exists.")

        # ユーザー作成
        new_user = User(
            email=email,
            hashed_password=hashed_password,
            role=role,
            is_active=True,
            is_verified=True,
            is_superuser=is_superuser,
        )

        session.add(new_user)

        if should_close:
            session.commit()
            session.refresh(new_user)
        else:
            # テスト用: commit する（Transaction Rollback で自動的にロールバックされる）
            session.commit()

        print(f"✅ Admin user created successfully!")
        print(f"   Email: {email}")
        print(f"   Role: {role}")
        print(f"   Superuser: {is_superuser}")

    except Exception as e:
        if should_close:
            session.rollback()
        raise
    finally:
        if should_close:
            session.close()


def create_admin_user_sync() -> None:
    """管理者ユーザーを作成（Poetry Scripts エントリーポイント）

    config から設定を読み込み:
        - config.auth.default_admin_email
        - config.auth.default_admin_password
        - config.auth.default_admin_role

    設定のカスタマイズ:
        config_hook.py で設定を上書きしてください。
        環境変数を使いたい場合も config_hook.py 内で管理します。

    Usage:
        poetry run create-admin

    Example:
        # config_hook.py で設定
        def hook_config(config):
            config.auth.default_admin_email = "admin@mycompany.com"
            config.auth.default_admin_password = "SecurePassword123!"
            return config
    """
    from fast_domain.config import config

    # config から設定を読み込み
    email = config.auth.default_admin_email
    password = config.auth.default_admin_password
    role = config.auth.default_admin_role

    try:
        # 同期関数を実行
        create_admin_user(
            email=email,
            password=password,
            role=role,
            is_superuser=True,
        )
    except ValueError as e:
        print(f"❌ Error: {e}")
        print(f"   User '{email}' already exists. Skipping creation.")
        exit(1)
    except RuntimeError as e:
        print(f"❌ Error: {e}")
        exit(1)
    except Exception as e:
        print(f"❌ Unexpected error: {e}")
        raise


if __name__ == "__main__":
    create_admin_user_sync()
