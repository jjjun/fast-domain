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

    # DB Session 取得（repom の _db_manager を使用）
    from repom.database import _db_manager

    if session is None:
        # Context manager を使用して自動管理
        with _db_manager.get_sync_session() as session:
            _create_user_in_session(session, email, hashed_password, role, is_superuser)
            session.commit()
        return
    else:
        # 外部から渡された session を使用（commit は呼び出し元の責任）
        _create_user_in_session(session, email, hashed_password, role, is_superuser)


def _create_user_in_session(session, email: str, hashed_password: str, role: str, is_superuser: bool):
    """Helper function to create user in the given session."""
    from fast_domain.auth.models import User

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
    session.flush()  # Ensure the object is persisted in the session

    print(f"✅ Admin user created successfully!")
    print(f"   Email: {email}")
    print(f"   Role: {role}")
    print(f"   Superuser: {is_superuser}")


def create_admin_user_sync() -> None:
    """管理者ユーザーを作成（Poetry Scripts エントリーポイント）

    config から設定を読み込み:
        - config.auth.default_admin_email
        - config.auth.default_admin_password
        - config.auth.default_admin_role

    設定のカスタマイズ:
        config_hook.py で設定を上書きしてください。
        環境変数を使いたい場合も config_hook.py 内で管理します。

    Note:
        Issue #011: モデルは config インポート前にロードする必要があります。
        create_admin_user() 内で User モデルをインポートするため、
        config 取得前に load_models() を実行します。

    Usage:
        poetry run create-admin

    Example:
        # config_hook.py で設定
        def hook_config(config):
            config.auth.default_admin_email = "admin@mycompany.com"
            config.auth.default_admin_password = "SecurePassword123!"
            return config
    """
    # Issue #011: モデルロードを config インポート前に実行
    try:
        from repom.utility import load_models
        load_models(context="cli_create_admin")
        print("✅ Models loaded for create-admin CLI")
    except ImportError:
        pass  # repom が利用できない場合はスキップ
    except Exception as e:
        print(f"⚠️ Warning: Failed to load models: {e}")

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
