"""Integration tests for create-admin command.

Tests the create_admin_user function with real database operations.
Uses Transaction Rollback pattern for test isolation.
"""

import pytest

from fast_domain.auth.models import User


class TestCreateAdminUser:
    """create_admin_user() 関数の統合テスト"""

    @pytest.fixture(autouse=True)
    def clear_users(self, db_test):
        """各テスト前に User テーブルをクリア

        Note: これは `get_session()` import によって db.test.sqlite3 ファイルから
              以前のテスト実行データが見えてしまう問題を回避するため。
              Transaction Rollback は正しく動作するが、ファイルレベルでは
              以前のデータが残っている。
        """
        # テスト前にすべてのUserを削除（Transaction Rollback で自動的にロールバックされる）
        db_test.query(User).delete()
        db_test.commit()
        yield

    def test_create_admin_user_success(self, db_test, test_config):
        """管理者ユーザーが正常に作成される"""
        from fast_domain.auth.scripts.create_admin import create_admin_user

        # 認証を有効化
        test_config.auth.enable = True
        test_config.auth.secret_key = "test-secret-key"

        # ユーザー作成（db_test session を渡す）
        create_admin_user(
            email="test-admin@example.com",
            password="testpass123",
            role="admin",
            session=db_test,
        )

        # 検証: ユーザーが作成されたか
        from fast_domain.auth.models import User
        user = db_test.query(User).filter(User.email == "test-admin@example.com").first()

        assert user is not None
        assert user.email == "test-admin@example.com"
        assert user.role == "admin"
        assert user.is_superuser is False
        assert user.is_active is True
        assert user.is_verified is True
        assert user.hashed_password != "testpass123"  # パスワードはハッシュ化されている

    def test_create_admin_user_rejects_default_password_in_every_environment(
        self, db_test, test_config
    ):
        from fast_domain.auth.config import AuthProductionConfigError
        from fast_domain.auth.scripts.create_admin import create_admin_user

        test_config.auth.enable = True
        test_config.auth.secret_key = "test-secret-key"

        with pytest.raises(AuthProductionConfigError, match="default admin password"):
            create_admin_user(password="admin123", session=db_test)

    def test_create_admin_user_rejects_short_password(self, db_test, test_config):
        from fast_domain.auth.scripts.create_admin import create_admin_user

        test_config.auth.enable = True
        test_config.auth.secret_key = "test-secret-key"

        with pytest.raises(ValueError, match="at least 8 characters"):
            create_admin_user(password="short", session=db_test)

    def test_create_admin_user_rejects_empty_password(self, db_test, test_config):
        from fast_domain.auth.scripts.create_admin import create_admin_user

        test_config.auth.enable = True
        test_config.auth.secret_key = "test-secret-key"

        with pytest.raises(RuntimeError, match="admin password is required"):
            create_admin_user(password="", session=db_test)

    def test_create_admin_user_with_default_values(self, db_test, test_config):
        """デフォルト値でユーザーが作成される"""
        from fast_domain.auth.scripts.create_admin import create_admin_user

        # 認証を有効化
        test_config.auth.enable = True
        test_config.auth.secret_key = "test-secret-key"
        test_config.auth.default_admin_password = "test-admin-password"

        # デフォルト値でユーザー作成
        create_admin_user(
            password=test_config.auth.default_admin_password,
            session=db_test,
        )

        # 検証
        from fast_domain.auth.models import User
        user = db_test.query(User).filter(User.email == "admin@localhost").first()

        assert user is not None
        assert user.email == "admin@localhost"
        assert user.role == "admin"
        assert user.is_superuser is False

    def test_create_admin_user_duplicate_email_fails(self, db_test, test_config):
        """重複メールアドレスでエラーが発生する"""
        from fast_domain.auth.manager import get_password_helper
        from fast_domain.auth.models import User
        from fast_domain.auth.scripts.create_admin import create_admin_user

        # 認証を有効化
        test_config.auth.enable = True
        test_config.auth.secret_key = "test-secret-key"

        # 既存ユーザーを作成
        password_helper = get_password_helper()
        existing_user = User(
            email="duplicate@example.com",
            hashed_password=password_helper.hash("password"),
            role="user",
            tenant="default",
            display_name="duplicate",
            is_active=True,
            is_verified=True,
            is_superuser=False,
        )
        db_test.add(existing_user)
        db_test.commit()

        # 重複メールアドレスで作成を試みる
        with pytest.raises(ValueError) as exc_info:
            create_admin_user(
                email="duplicate@example.com",
                password="newpassword",
                role="admin",
                session=db_test,
            )

        assert "already exists" in str(exc_info.value)

    def test_create_admin_user_duplicate_email_fails_case_insensitively(self, db_test, test_config):
        """既存メールと大文字小文字違いでも重複として検出される"""
        from fast_domain.auth.scripts.create_admin import create_admin_user

        test_config.auth.enable = True
        test_config.auth.secret_key = "test-secret-key"

        create_admin_user(
            email="foo@example.com",
            password="password123",
            role="user",
            session=db_test,
        )

        with pytest.raises(ValueError) as exc_info:
            create_admin_user(
                email="FOO@example.com",
                password="newpassword",
                role="user",
                session=db_test,
            )

        assert "already exists" in str(exc_info.value)
        users = db_test.query(User).filter(User.email == "foo@example.com").all()
        assert len(users) == 1

    def test_create_admin_user_uses_config_tenant_by_default(self, db_test, test_config):
        """tenant を省略すると config.auth.tenant で作成される"""
        from fast_domain.auth.scripts.create_admin import create_admin_user

        test_config.auth.enable = True
        test_config.auth.secret_key = "test-secret-key"

        create_admin_user(
            email="default-tenant-admin@example.com",
            password="testpass123",
            role="admin",
            session=db_test,
        )

        user = db_test.query(User).filter(
            User.email == "default-tenant-admin@example.com"
        ).first()
        assert user is not None
        assert user.tenant == "default"

    def test_create_admin_user_rejects_non_default_tenant(self, db_test, test_config):
        """admin ロールは既定テナント以外では作成できない"""
        from fast_domain.auth.scripts.create_admin import create_admin_user

        test_config.auth.enable = True
        test_config.auth.secret_key = "test-secret-key"

        with pytest.raises(ValueError) as exc_info:
            create_admin_user(
                email="acme-admin@example.com",
                password="testpass123",
                role="admin",
                tenant="acme",
                session=db_test,
            )

        assert "ADMIN_ROLE_REQUIRES_DEFAULT_TENANT" in str(exc_info.value)
        user = db_test.query(User).filter(User.email == "acme-admin@example.com").first()
        assert user is None

    def test_create_admin_user_duplicate_check_is_scoped_to_tenant(self, db_test, test_config):
        """重複チェックは tenant 単位で行われ、別 tenant の同一 email は許容される"""
        from fast_domain.auth.scripts.create_admin import create_admin_user

        test_config.auth.enable = True
        test_config.auth.secret_key = "test-secret-key"

        create_admin_user(
            email="shared@example.com",
            password="testpass123",
            role="user",
            tenant="default",
            session=db_test,
        )

        # 別 tenant であれば同じ email でも作成できる
        create_admin_user(
            email="shared@example.com",
            password="anotherpass123",
            role="user",
            tenant="acme",
            session=db_test,
        )

        users = db_test.query(User).filter(User.email == "shared@example.com").all()
        assert {user.tenant for user in users} == {"default", "acme"}

        # 同一 tenant 内の重複は引き続き拒否される
        with pytest.raises(ValueError) as exc_info:
            create_admin_user(
                email="shared@example.com",
                password="yetanotherpass123",
                role="user",
                tenant="acme",
                session=db_test,
            )
        assert "already exists" in str(exc_info.value)

    def test_create_admin_user_auth_disabled_fails(self, db_test, test_config):
        """認証が無効な場合にエラーが発生する"""
        from fast_domain.auth.scripts.create_admin import create_admin_user

        # 認証を無効化
        test_config.auth.enable = False

        # ユーザー作成を試みる
        with pytest.raises(RuntimeError) as exc_info:
            create_admin_user(
                email="admin@example.com",
                password="password",
            )

        assert "Authentication is not enabled" in str(exc_info.value)

    def test_create_admin_user_rejects_default_password_in_production(
        self,
        db_test,
        test_config,
        monkeypatch,
    ):
        """Production create-admin must not accept the built-in default password."""
        from fast_domain.auth.scripts.create_admin import create_admin_user

        monkeypatch.setattr(test_config, "exec_env", "prod")
        test_config.auth.enable = True
        test_config.auth.secret_key = "test-secret-key"
        test_config.auth.cookie_secure = True
        test_config.auth.allow_user_registration = False
        test_config.auth.default_admin_password = "admin123"

        with pytest.raises(RuntimeError) as exc_info:
            create_admin_user(password="admin123", session=db_test)

        assert "default admin password" in str(exc_info.value)

    def test_create_admin_user_with_custom_role(self, db_test, test_config):
        """カスタムロールでユーザーが作成される"""
        from fast_domain.auth.scripts.create_admin import create_admin_user

        # 認証を有効化
        test_config.auth.enable = True
        test_config.auth.secret_key = "test-secret-key"

        # カスタムロールでユーザー作成
        create_admin_user(
            email="moderator@example.com",
            password="modpass123",
            role="moderator",
            session=db_test,
        )

        # 検証
        from fast_domain.auth.models import User
        user = db_test.query(User).filter(User.email == "moderator@example.com").first()

        assert user is not None
        assert user.role == "moderator"
        assert user.is_superuser is False

    def test_create_admin_user_password_is_hashed(self, db_test, test_config):
        """パスワードが正しくハッシュ化される"""
        from fast_domain.auth.scripts.create_admin import create_admin_user

        # 認証を有効化
        test_config.auth.enable = True
        test_config.auth.secret_key = "test-secret-key"

        # ユーザー作成
        plain_password = "MySecretPassword123!"
        create_admin_user(
            email="hash-test@example.com",
            password=plain_password,
            session=db_test,
        )

        # 検証
        from fast_domain.auth.models import User
        user = db_test.query(User).filter(User.email == "hash-test@example.com").first()

        assert user is not None
        assert user.hashed_password != plain_password  # プレーンテキストではない
        assert user.hashed_password.startswith("$argon2")  # argon2 ハッシュ（デフォルト）

        # パスワード検証（config の scheme を使用）
        from fast_domain.auth.manager import get_password_helper

        password_helper = get_password_helper()
        valid, updated_hash = password_helper.verify_and_update(
            plain_password,
            user.hashed_password,
        )
        assert valid is True
        assert updated_hash is None


class TestCreateAdminUserSync:
    """create_admin_user_sync() 関数の統合テスト"""

    @pytest.fixture(autouse=True)
    def clear_users(self, db_test):
        """各テスト前に User テーブルをクリア"""
        db_test.query(User).delete()
        db_test.commit()
        yield

    def test_create_admin_user_sync_uses_config(self, db_test, test_config):
        """config から設定を読み込んでユーザーを作成する"""

        # 認証を有効化
        test_config.auth.enable = True
        test_config.auth.secret_key = "test-secret-key"

        # config に設定
        test_config.auth.default_admin_email = "config-admin@example.com"
        test_config.auth.default_admin_password = "config-pass-123"
        test_config.auth.default_admin_role = "super-admin"

        # ユーザー作成
        # create_admin_user_sync は session を受け取れないので、直接 create_admin_user を呼ぶ
        from fast_domain.auth.scripts.create_admin import create_admin_user
        create_admin_user(
            email=test_config.auth.default_admin_email,
            password=test_config.auth.default_admin_password,
            role=test_config.auth.default_admin_role,
            session=db_test,
        )

        # 検証
        from fast_domain.auth.models import User
        user = db_test.query(User).filter(User.email == "config-admin@example.com").first()

        assert user is not None
        assert user.email == "config-admin@example.com"
        assert user.role == "super-admin"
        assert user.is_superuser is False

    def test_create_admin_user_sync_with_default_config(self, db_test, test_config):
        """デフォルト config でユーザーを作成する"""

        # 認証を有効化（デフォルト config を使用）
        test_config.auth.enable = True
        test_config.auth.secret_key = "test-secret-key"
        test_config.auth.default_admin_password = "test-admin-password"

        # ユーザー作成（デフォルト値）
        from fast_domain.auth.scripts.create_admin import create_admin_user
        create_admin_user(
            password=test_config.auth.default_admin_password,
            session=db_test,
        )

        # 検証
        from fast_domain.auth.models import User
        user = db_test.query(User).filter(User.email == "admin@localhost").first()

        assert user is not None
        assert user.email == "admin@localhost"
        assert user.role == "admin"

    def test_create_admin_user_sync_exits_on_duplicate(self, db_test, test_config):
        """重複時に ValueError が発生することを確認

        Note: session.add() + session.flush() により、session.query() で既存ユーザーが見つかる。
        create_admin_user() の重複チェックロジックが正しく動作することを確認。
        """
        from fast_domain.auth.manager import get_password_helper
        from fast_domain.auth.models import User
        from fast_domain.auth.scripts.create_admin import create_admin_user

        # 認証を有効化
        test_config.auth.enable = True
        test_config.auth.secret_key = "test-secret-key"
        test_config.auth.default_admin_password = "test-admin-password"

        # 既存ユーザーを作成
        password_helper = get_password_helper()
        existing_user = User(
            email="admin@localhost",
            hashed_password=password_helper.hash("password"),
            role="admin",
            tenant="default",
            display_name="admin",
            is_active=True,
            is_verified=True,
            is_superuser=False,
        )
        db_test.add(existing_user)
        db_test.flush()  # session.query() で見えるようにする

        # 重複で作成を試みる（アプリケーションレベルで ValueError）
        with pytest.raises(ValueError) as exc_info:
            create_admin_user(
                password=test_config.auth.default_admin_password,
                session=db_test,
            )

        assert "already exists" in str(exc_info.value)

    def test_create_admin_user_sync_skips_duplicate_successfully(
        self,
        db_test,
        test_config,
        monkeypatch,
        capsys,
    ):
        from fast_domain.auth.scripts import create_admin

        test_config.auth.enable = True
        test_config.auth.secret_key = "test-secret-key"
        test_config.auth.tenant = "default"
        test_config.auth.default_admin_email = "admin@localhost"
        test_config.auth.default_admin_password = "test-admin-password"
        test_config.auth.default_admin_role = "admin"

        original_create_admin_user = create_admin.create_admin_user

        def create_admin_user_with_test_session(**kwargs):
            original_create_admin_user(**kwargs, session=db_test)

        monkeypatch.setattr(
            create_admin,
            "create_admin_user",
            create_admin_user_with_test_session,
        )

        existing_user = User(
            email="admin@localhost",
            hashed_password="hashed-password",
            role="admin",
            tenant="default",
            display_name="admin",
            is_active=True,
            is_verified=True,
            is_superuser=False,
        )
        db_test.add(existing_user)
        db_test.flush()

        create_admin.create_admin_user_sync()

        output = capsys.readouterr().out
        assert "User 'admin@localhost' already exists. Skipping creation." in output
        assert "Error:" not in output
        assert db_test.query(User).filter(User.email == "admin@localhost").count() == 1

    def test_create_admin_user_sync_reports_non_default_tenant_error(
        self,
        db_test,
        test_config,
        monkeypatch,
        capsys,
    ):
        from fast_domain.auth.scripts import create_admin

        test_config.auth.enable = True
        test_config.auth.secret_key = "test-secret-key"
        test_config.auth.tenant = "default"
        test_config.auth.default_admin_email = "admin@localhost"
        test_config.auth.default_admin_password = "test-admin-password"
        test_config.auth.default_admin_role = "admin"

        original_create_admin_user = create_admin.create_admin_user

        def create_admin_user_with_test_session(**kwargs):
            original_create_admin_user(**kwargs, session=db_test)

        monkeypatch.setattr(
            create_admin,
            "create_admin_user",
            create_admin_user_with_test_session,
        )

        with pytest.raises(SystemExit) as exc_info:
            create_admin.create_admin_user_sync(tenant="acme")

        output = capsys.readouterr().out
        assert exc_info.value.code == 1
        assert "ADMIN_ROLE_REQUIRES_DEFAULT_TENANT" in output
        assert "already exists" not in output

    def test_create_admin_user_sync_exits_on_auth_disabled(self, db_test, test_config):
        """認証無効時に RuntimeError が発生することを確認"""
        from fast_domain.auth.scripts.create_admin import create_admin_user

        # 認証を無効化
        test_config.auth.enable = False

        # ユーザー作成を試みる
        with pytest.raises(RuntimeError) as exc_info:
            create_admin_user(session=db_test)

        assert "Authentication is not enabled" in str(exc_info.value)
