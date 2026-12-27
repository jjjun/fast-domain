import functools
import ipaddress
import os
import socket
from copy import deepcopy
from typing import Any, Optional
from unittest.mock import NonCallableMock

import pytest
import pytest_asyncio
from sqlalchemy import inspect
from sqlalchemy.pool import StaticPool

# 環境変数を設定
os.environ['EXEC_ENV'] = 'test'

# fmt: off
from repom.testing import create_async_test_fixtures, create_test_fixtures

from fast_domain.testing import (  # noqa: F401
    api_client,
    auth_api_client,
    rsa_test_key_pair,
)
from fast_domain.testing.fixtures import (  # noqa: F401
    auth_client_factory,
    synchronous_errorlog_capture,
    test_client_factory,
)

# fmt: on


@pytest.fixture(autouse=True)
def block_external_network(request, monkeypatch):
    if request.node.get_closest_marker("allow_network"):
        yield
        return

    original_getaddrinfo = socket.getaddrinfo
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def check_host(host):
        if isinstance(host, bytes):
            host = host.decode("ascii", errors="replace")
        if host is None:
            return

        if isinstance(host, str):
            normalized_host = host.rstrip(".").lower()
            if normalized_host in {"localhost", "testserver"}:
                return
            try:
                address = ipaddress.ip_address(normalized_host)
            except ValueError:
                pytest.fail(
                    "Real network access is blocked in tests: "
                    f"non-loopback host {host!r} was requested"
                )
            if address.is_loopback:
                return
            if isinstance(address, ipaddress.IPv6Address):
                mapped_address = address.ipv4_mapped
                if mapped_address is not None and mapped_address.is_loopback:
                    return

        pytest.fail(
            "Real network access is blocked in tests: "
            f"non-loopback host {host!r} was requested"
        )

    def guarded_getaddrinfo(host, *args, **kwargs):
        check_host(host)
        return original_getaddrinfo(host, *args, **kwargs)

    def check_socket_address(sock, address):
        # socket.AF_UNIX is not defined on Windows.
        if sock.family == getattr(socket, "AF_UNIX", None):
            return
        host = address[0] if isinstance(address, tuple) and address else address
        check_host(host)

    def guarded_connect(sock, address):
        check_socket_address(sock, address)
        return original_connect(sock, address)

    def guarded_connect_ex(sock, address):
        check_socket_address(sock, address)
        return original_connect_ex(sock, address)

    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    yield


# A mock that stands in for fast_domain.config.config answers every attribute
# with another mock. get_fast_domain_logger hands those to the basekit logger
# factory, and os.fspath() of a mock is "<mock type name>/<mock name>/<id>", so
# the factory opens MagicMock/config.log_file_path/<id>_<date>.log in the
# working directory and writes SQLAlchemy echo to it for the rest of the run.
# Two checks keep such files out: fail_on_mock_logger_settings stops a mock at
# the logger factory, and fail_on_new_mock_path_files reports a file that any
# other code creates from a mock path.

# Keyword of the logger factory -> config attribute that get_fast_domain_logger
# reads for it.
_LOGGER_SETTINGS = {
    "log_file_path": "log_file_path",
    "level": "log_level",
    "sqlalchemy_echo": "enable_sqlalchemy_echo",
    "sqlalchemy_echo_level": "sqlalchemy_echo_level",
}


@pytest.fixture(scope="session", autouse=True)
def fail_on_mock_logger_settings():
    """Fail a test that hands a mock to the fast_domain logger factory.

    ``get_fast_domain_logger`` is the only caller of the basekit logger
    factory (``fast_domain.get_logger``) and passes the config's logger
    settings to it. This wraps that one name for the session. A call with
    real settings goes to the factory unchanged, also when a module creates
    its logger at import time. A call with a mock setting fails the running
    test before the factory is called. That does not depend on test order,
    while the file the factory would open does: it opens none when an earlier
    test left a handler on the SQLAlchemy logger.

    Give a stand-in config real logger settings with
    ``tests.support.config.set_logger_settings``.

    The failure is raised where the logger is created. Code under test that
    catches ``BaseException`` there (the invoke task tracking does) hides it;
    no file is created in that case either, because the factory is not
    called.
    """
    import fast_domain

    get_logger = fast_domain.get_logger

    @functools.wraps(get_logger)
    def checked_get_logger(*args, **settings):
        mocked = [
            f"config.{attribute}"
            for keyword, attribute in _LOGGER_SETTINGS.items()
            if isinstance(settings.get(keyword), NonCallableMock)
        ]
        if mocked:
            pytest.fail(
                f"get_fast_domain_logger got a mock for {', '.join(mocked)}. "
                "A mock stands in for fast_domain.config.config: call "
                "tests.support.config.set_logger_settings() on it."
            )
        return get_logger(*args, **settings)

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(fast_domain, "get_logger", checked_get_logger)
        yield


# The mock types that os.fspath() accepts. A path made from one starts with
# the name of its type.
_MOCK_PATH_DIR_NAMES = ("MagicMock", "NonCallableMagicMock", "AsyncMock")


def _files_under_mock_named_dirs(root):
    found = set()
    for name in _MOCK_PATH_DIR_NAMES:
        # os.walk() yields nothing for a directory that does not exist.
        for directory, _, file_names in os.walk(os.path.join(root, name)):
            found.update(os.path.join(directory, file_name) for file_name in file_names)
    return found


@pytest.fixture(scope="session")
def _known_mock_path_files(request):
    """Files under a mock-named directory that are old or already reported.

    The directories can hold files from earlier runs, so the check below
    compares against this set and does not require them to be absent.
    """
    return _files_under_mock_named_dirs(request.config.invocation_params.dir)


@pytest.fixture(autouse=True)
def fail_on_new_mock_path_files(request, _known_mock_path_files):
    """Fail a test that leaves a new file under ``MagicMock/`` in the working directory.

    ``fail_on_mock_logger_settings`` keeps mocks away from the logger factory.
    This check covers the rest: any other code that opens a path it got from a
    mock. It sees only what reaches the disk, so it reports a leak after the
    file exists.

    The check runs after every test, in every pytest-xdist worker, and each
    process reports a file once. Only files that appear during the run count,
    so a run that creates none cannot fail here, whatever the number of
    workers.
    """
    yield
    new_files = (
        _files_under_mock_named_dirs(request.config.invocation_params.dir)
        - _known_mock_path_files
    )
    if not new_files:
        return
    _known_mock_path_files.update(new_files)
    listing = "\n".join(f"  {path}" for path in sorted(new_files))
    pytest.fail(
        "New files under a mock-named directory in the working directory:\n"
        f"{listing}\n"
        "A mock was used as a path: os.fspath() of a MagicMock is "
        "'MagicMock/<mock name>/<id>', so the directory names the mocked "
        "attribute. Give the mock a real value for it.\n"
        "The files appeared after the previous test of this process ended: "
        "this test, one of its fixtures or the teardown of a wider-scoped "
        "fixture created them, or, under pytest-xdist, a test that ran at "
        "the same time in another worker.",
        pytrace=False,
    )


@pytest.fixture(autouse=True)
def _pin_youtube_po_token_provider_disabled(monkeypatch):
    """Pin the PO Token provider setting so tests do not inherit it
    from the developer's environment.

    `FAST_DOMAIN_YOUTUBE_PO_TOKEN_PROVIDER_ENABLED` reaches
    `config.assets.youtube_download_po_token_provider_enabled` via
    `apply_asset_env_overrides` before tests run. Tests that build yt-dlp
    commands assume the setting is off; with it on, `_build_ytdlp_command`
    probes the provider server and fails when it is not running. Tests that
    mean to exercise the enabled path set the attribute to True themselves.
    """
    from fast_domain.config import config

    monkeypatch.setattr(
        config.assets, "youtube_download_po_token_provider_enabled", False
    )


@pytest.fixture(scope="session", autouse=True)
def disable_arq_for_tests():
    """テスト環境で ARQ を無効化

    Note:
    - テスト環境では Redis が起動していることを想定しない
    - config_hook.py では `config.arq.enable = True` が設定されるが、
      テスト環境では ARQ 機能は不要
    - この fixture で `config.arq.enable = False` に上書きして、
      テスト中の Redis 接続タイムアウトエラーを防止
    """
    from fast_domain.config import config
    config.arq.enable = False

    yield


@pytest.fixture(scope="session")
def production_password_helper():
    from fast_domain.auth.manager import _get_password_helper_cached

    return _get_password_helper_cached()


@pytest.fixture
def clear_info_service_caches():
    from fast_domain.info.cache import reset_info_caches

    reset_info_caches()
    yield
    reset_info_caches()


@pytest.fixture(scope="session")
def rsa_key_pair():
    return rsa_test_key_pair()[:2]


@pytest.fixture(scope="session", autouse=True)
def use_cheap_password_helper(production_password_helper):
    from fastapi_users.password import PasswordHelper
    from pwdlib import PasswordHash
    from pwdlib.hashers.argon2 import Argon2Hasher

    from fast_domain.auth import manager

    test_password_helper = PasswordHelper(
        PasswordHash(
            (
                Argon2Hasher(
                    time_cost=1,
                    memory_cost=8,
                    parallelism=1,
                    hash_len=32,
                    salt_len=16,
                ),
            )
        )
    )

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(
            manager,
            "_get_password_helper_cached",
            lambda: test_password_helper,
        )
        yield


# repom のテスティングフィクスチャを使用
# Transaction Rollback パターンで高速かつ分離されたテスト環境を提供

# =====================================================================
# Database Configuration (repom config に完全委任)
# =====================================================================
#
# repom の config.db_url は、この repo の config hook
# (fast_domain.config_hook:hook_config) のもとで次の DB を指します:
#   - exec_env == 'test' → sqlite:///:memory: (自動、高速)
#   - exec_env == 'dev'  → PostgreSQL の fast_domain_dev
#   - exec_env == 'prod' → PostgreSQL の fast_domain
#
# テスト環境の利点:
#   - 35倍速い（ファイルI/Oゼロ）
#   - "database is locked" エラーなし
#   - sync/async混在でも問題なし
#
# ファイルベースでテストしたい場合（レアケース）:
#   file_backed_task_log_database fixture を使う。この fixture は repom の
#   config.sqlite.use_in_memory_for_tests を False にして、manager の sync engine を
#   tmp_path の SQLite ファイルに向け、そこに task_logs と error_logs の
#   テーブルだけを作る。
#   SQLite ファイルの既定の名前は、dev が {db_name}_dev.sqlite3、test が
#   {db_name}_test.sqlite3、prod が {db_name}.sqlite3。この repo の db_name は
#   fast_domain なので、テスト環境の既定のファイルは data/repom/fast_domain_test.sqlite3。
#
# =====================================================================


def load_test_models():
    """テスト用モデルをロード（User, Product, AuthUser, TaskLog）

    Note:
    - いくつかのテストで sys.modules がクリアされるため、
      同じモデルが再 import されるケースがある
    - 既に MetaData に同名テーブルがある場合は import をスキップし、
      `Table already defined` を回避する
    """
    from repom.database import Base

    table_names = Base.metadata.tables.keys()

    if "users" not in table_names:
        from tests.fixtures.test_models.user import User  # noqa: F401

    if "products" not in table_names:
        from tests.fixtures.test_models.product import Product  # noqa: F401

    if "auth_users" not in table_names:
        from fast_domain.auth.models import User as AuthUser  # noqa: F401

    if "task_logs" not in table_names:
        from fast_domain.invoke.models import TaskLog  # noqa: F401

    if "asset_items" not in table_names:
        from fast_domain.assets.models import (  # noqa: F401
            AssetItemAudioModel,
            AssetItemImageModel,
            AssetItemLinkModel,
            AssetItemModel,
            AssetItemTagLinkModel,
            AssetItemTagModel,
            AssetItemVideoModel,
            AssetItemYoutubeModel,
        )


def _create_missing_test_tables(connection):
    from repom.database import Base

    existing_tables = set(inspect(connection).get_table_names())
    if any(
        table.name not in existing_tables
        for table in Base.metadata.tables.values()
    ):
        Base.metadata.create_all(bind=connection)


# 同期版（既存テスト用）
# repom config に完全委任（exec_env='test' → sqlite:///:memory:）
db_engine, db_test = create_test_fixtures(
    model_loader=load_test_models,
    bind_global_manager=True,
)

# async 版（FastAPI Users など async ライブラリ用）
# repom config に完全委任（exec_env='test' → sqlite:///:memory:）
async_db_engine, async_db_test = create_async_test_fixtures(
    model_loader=load_test_models,
    bind_global_manager=True,
)


@pytest.fixture(scope="function", autouse=True)
def setup_db_manager_tables(db_engine):
    """_db_manager 用テーブルの存在を各テスト前に保証する

    Note:
    - 一部テストは _db_manager の engine を dispose するため、
      session スコープで 1 回だけ create_all だと途中でテーブルが消える。
    - function スコープで既存テーブルを確認し、欠けている場合だけ create_all を実行して、
      internal session 系テストの安定性を確保する。
    """
    from repom.database import get_db_manager

    # テスト用モデルをロード
    load_test_models()

    with get_db_manager().bind_engine_for_tests(db_engine):
        _create_missing_test_tables(db_engine)
        yield


@pytest.fixture
def global_db_manager():
    from repom.database import get_db_manager

    return get_db_manager()


@pytest.fixture
def file_backed_task_log_database(global_db_manager, monkeypatch, tmp_path):
    from repom.config import config as repom_config

    db_file = "task_log_file_backed.sqlite3"
    original_sqlite = {
        "db_path": repom_config.sqlite.db_path,
        "db_file": repom_config.sqlite.db_file,
        "use_in_memory_for_tests": repom_config.sqlite.use_in_memory_for_tests,
    }
    monkeypatch.setenv("CONFIG_HOOK", "fast_domain.config_hook:hook_config")
    monkeypatch.setenv("SQLITE_USE_FILE_DB", "1")
    monkeypatch.setenv("SQLITE_DB_PATH", str(tmp_path))
    monkeypatch.setenv("SQLITE_DB_FILE", db_file)

    global_db_manager.dispose_sync()
    repom_config.sqlite.db_path = str(tmp_path)
    repom_config.sqlite.db_file = db_file
    repom_config.sqlite.use_in_memory_for_tests = False

    try:
        from fast_domain.errorlog.models import ErrorLog
        from fast_domain.invoke.models import TaskLog

        file_engine = global_db_manager.get_sync_engine()
        assert file_engine.url.database != ":memory:"
        assert not isinstance(file_engine.pool, StaticPool)

        with global_db_manager.get_sync_transaction() as session:
            TaskLog.__table__.create(bind=session.bind, checkfirst=True)
            ErrorLog.__table__.create(bind=session.bind, checkfirst=True)
        yield
    finally:
        global_db_manager.dispose_sync()
        repom_config.sqlite.db_path = original_sqlite["db_path"]
        repom_config.sqlite.db_file = original_sqlite["db_file"]
        repom_config.sqlite.use_in_memory_for_tests = original_sqlite[
            "use_in_memory_for_tests"
        ]
        _create_missing_test_tables(global_db_manager.get_sync_engine())


@pytest_asyncio.fixture(scope="function", autouse=True)
async def setup_async_db_manager_tables(request):
    if "async_db_test" not in request.fixturenames:
        yield
        return

    from repom.database import get_db_manager

    engine = request.getfixturevalue("async_db_engine")
    load_test_models()

    with get_db_manager().bind_engine_for_tests(engine):
        async with engine.begin() as connection:
            await connection.run_sync(_create_missing_test_tables)
        yield


@pytest.fixture(autouse=True, scope="session")
def setup_test_task_packages():
    """テスト環境用の invoke タスクパッケージを設定"""
    from fast_domain.config import config

    # invoke loader は package-based のみを使用
    config.tasks.task_packages = ["tests.fixtures.invoke_tasks"]
    config.allowed_package_prefixes.add("tests.")

    yield


@pytest.fixture
def test_config():
    """テスト用config設定（自動復元）

    このfixtureを使うことで、configの手動復元（try-finally）が不要になる。
    テスト実行後、自動的に元の設定に戻される。

    Usage:
        def test_something(test_config):
            test_config.model_locations = ['tests.fixtures.test_models']
            # ... テスト実行 ...
            # 自動的に元の設定に戻される

    Returns:
        FastDomainConfig: fast_domain.config.config インスタンス
    """
    from fast_domain.config import config

    # 現在の設定を保存
    original = {
        'model_locations': config.model_locations,
        'model_excluded_dirs': config.model_excluded_dirs,
        'allowed_package_prefixes': config.allowed_package_prefixes,
        'discovery_strict': config.discovery_strict,
        'auth': deepcopy(config.auth),
    }

    # テスト用デフォルト設定を適用
    config.model_locations = ['tests.fixtures.test_models']
    config.model_excluded_dirs = {'__pycache__', '.git'}
    config.allowed_package_prefixes = {'tests.', 'fast_domain.'}
    config.discovery_strict = False

    yield config

    # テスト後に自動復元
    for key, value in original.items():
        setattr(config, key, value)


@pytest.fixture
def symlinked_data_path(monkeypatch, tmp_path):
    """Point ``config.data_path`` at a symlink and leave every upload path unset."""
    from fast_domain.config import config

    real_dir = tmp_path / "real_data"
    real_dir.mkdir()
    link = tmp_path / "data_link"
    try:
        link.symlink_to(real_dir, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available")
    monkeypatch.setattr(config, "data_path", str(link))
    monkeypatch.setattr(config.files, "upload_path", None)
    monkeypatch.setattr(config.files, "upload_file_path", None)
    monkeypatch.setattr(config.files, "upload_asset_path", None)
    return link


# --- Authentication Test Fixtures ---


@pytest_asyncio.fixture
async def test_user(async_db_test):
    """テスト用標準ユーザー

    Email: test@test.com
    Password: testpass123
    Role: user

    Usage:
        async def test_something(test_user):
            assert test_user.email == "test@test.com"
            # パスワード: "testpass123" でログイン可能
    """
    from tests.factories import UserFactory

    user = UserFactory.with_password(
        password="testpass123",
        email="test@test.com",
        role="user",
        is_superuser=False,
    )
    async_db_test.add(user)
    await async_db_test.commit()
    await async_db_test.refresh(user)

    return user


@pytest_asyncio.fixture
async def admin_user(async_db_test):
    """テスト用管理者ユーザー

    Email: admin@test.com
    Password: adminpass123
    Role: admin

    Usage:
        async def test_admin_feature(admin_user):
            assert admin_user.role == "admin"
            # パスワード: "adminpass123" でログイン可能
    """
    from tests.factories import UserFactory

    user = UserFactory.with_password(
        password="adminpass123",
        email="admin@test.com",
        role="admin",
        is_superuser=False,
    )
    async_db_test.add(user)
    await async_db_test.commit()
    await async_db_test.refresh(user)

    return user


# --- Authenticated Client Fixtures ---


@pytest.fixture(scope="session")
def auth_test_app():
    from tests.support.auth import build_auth_app

    return build_auth_app(auth_config={"allow_user_registration": True})


@pytest.fixture(scope="session")
def openapi_schema(auth_test_app):
    return auth_test_app.openapi()


@pytest.fixture
def shared_auth_api_client(test_config, auth_test_app, auth_client_factory):  # noqa: F811 - pytest fixture injection
    test_config.auth.enable = True
    test_config.auth.allow_user_registration = True
    return auth_client_factory(
        auth_test_app,
        auth_config={"allow_user_registration": True},
    )


@pytest.fixture
def private_auth_api_client(test_config, auth_client_factory):  # noqa: F811 - pytest fixture injection
    from tests.support.auth import build_auth_app

    test_config.auth.enable = True
    test_config.auth.allow_user_registration = True
    auth_config = {"allow_user_registration": True}
    app = build_auth_app(auth_config=auth_config)
    return auth_client_factory(
        app,
        auth_config=auth_config,
    )


@pytest.fixture
def admin_token(shared_auth_api_client, admin_user):
    from tests.support.auth import login_for_user

    return login_for_user(shared_auth_api_client, admin_user.email, "adminpass123")


@pytest.fixture
def user_token(shared_auth_api_client, test_user):
    from tests.support.auth import login_for_user

    return login_for_user(shared_auth_api_client, test_user.email, "testpass123")


@pytest.fixture(autouse=True)
def reset_rate_limit_store():
    from fast_domain.auth.rate_limit import reset_rate_limit_store

    reset_rate_limit_store()
    yield
    reset_rate_limit_store()


@pytest.fixture
def clear_users(db_test):
    from fast_domain.auth.models import User

    db_test.query(User).delete()
    db_test.commit()
    yield


@pytest.fixture
def google_id_token_verifier(monkeypatch):
    from unittest.mock import AsyncMock

    verifier = AsyncMock()
    monkeypatch.setattr(
        "fast_domain.auth.api.routes.google.verify_google_id_token",
        verifier,
    )
    return verifier


@pytest.fixture
def auth_client_factory_async(async_db_test):
    """認証付きTestClient factory（get_db_session を差し替えない版）

    この repo の tests/conftest.py にだけある fixture です。
    create_db_test_users() と組み合わせて使用します。
    fast_domain.testing の auth_client_factory との違いは、get_db_session を
    差し替えないことです。

    差し替える依存:
        - get_user_db と get_async_db_session を async_db_test に差し替えます。
          auth の route と、get_async_db_session を使う route は、
          同一トランザクション内でデータを読み書きします。
        - get_db_session は差し替えません。get_db_session を使う sync の route は、
          repom の manager の session を受け取ります。テストが db_test も要求していれば、
          その session は db_test のトランザクションに参加します。要求していなければ、
          route が commit した書き込みは sync のテスト用 DB にそのまま残り、
          テスト終了時に rollback されません。
        - sync のテスト用 DB と async のテスト用 DB は別の DB です。
          async_db_test で作ったデータは、sync の session からは読めません。

    Usage:
        基本的な使用方法::

            @pytest_asyncio.fixture
            async def test_users(async_db_test):
                '''Async session でユーザーを作成'''
                return await create_db_test_users(async_db_test)

            @pytest.fixture
            def client(auth_client_factory_async, auth_test_app):
                return auth_client_factory_async(auth_test_app)

            def test_login(client, test_users):
                response = client.post(
                    "/auth/login",
                    data={"username": test_users[0].email, "password": "password123"},
                )
                assert response.status_code == 200

    Note:
        - sync の route に db_test を渡すテストでは auth_client_factory を使います。
          その場合も、ログインするユーザーは create_db_test_users(async_db_test) で作ります。
        - 詳細は docs/guides/testing/README.md と docs/guides/testing/async_testing.md を参照

    See Also:
        - auth_client_factory: get_db_session も db_test に差し替えるファクトリ
        - create_db_test_users: Async 版ユーザー作成
    """
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from fast_domain.config import config
    from fast_domain.testing import _clear_auth_overrides, create_auth_test_client

    created_apps: list[FastAPI] = []
    original_auth = deepcopy(config.auth)
    auth_enabled = original_auth.enable

    def _factory(
        app: FastAPI,
        auth_config: Optional[dict[str, Any]] = None,
    ) -> TestClient:
        # get_async_db_session を使うビジネスロジックも async_db_test を使う
        # sync_db_session=None → get_db_session は差し替えない
        client = create_auth_test_client(
            app,
            async_db_test,
            auth_config,
            sync_db_session=None  # 重要: get_db_session を差し替えない
        )
        created_apps.append(app)
        return client

    def _teardown() -> None:
        for app in created_apps:
            _clear_auth_overrides(app, auth_enabled=auth_enabled)
        config.auth = original_auth

    try:
        yield _factory
    finally:
        _teardown()


@pytest.fixture
def auth_api_client_async(test_config, auth_test_app, auth_client_factory_async):
    """認証付きデフォルトアプリクライアント（Async専用）

    create_db_test_users() と組み合わせて使用するための async 専用クライアント。

    Usage:
        @pytest_asyncio.fixture
        async def test_users(async_db_test):
            return await create_db_test_users(async_db_test)

        def test_api(auth_api_client_async, test_users):
            response = auth_api_client_async.get("/users")
            assert response.status_code == 200
    """
    return auth_client_factory_async(
        auth_test_app,
        auth_config={"allow_user_registration": True},
    )


@pytest.fixture(scope="session", autouse=True)
def dual_auth_config():
    """Bearer + Cookie 両方を有効化した認証設定（セッション全体で1回）

    この fixture は autouse=True により、全テスト実行前に自動的に実行されます。
    configure_auth() が runtime に認証バックエンドを設定するため、
    テスト用の認証設定を各アプリの生成前に適用します。

    Note:
        - このfixture は主にテスト用の Cookie 設定をカスタマイズするために使用
        - scope="session" により、全テスト実行前に1度だけ設定される
        - autouse=True により、明示的に指定しなくても自動実行される
    """
    from fast_domain.auth.config import AuthConfig
    from fast_domain.config import config

    # The dev config hook switches auth to RS256 when this checkout has key
    # files under data/, and reads the initial admin password from .env.
    # CI has neither, so reset those fields to the AuthConfig defaults (HS256)
    # to run the same auth path locally as in CI, including the HS* 32-byte
    # secret check. Tests that exercise RS256 configure it themselves.
    defaults = AuthConfig()
    for field_name in (
        "algorithm",
        "private_key",
        "public_key",
        "key_id",
        "access_token_issuer",
        "access_token_audience",
        "jwks_enabled",
        "default_admin_password",
    ):
        setattr(config.auth, field_name, getattr(defaults, field_name))

    # 認証を有効化
    config.auth.enable = True
    config.auth.secret_key = "test-auth-secret-key-with-at-least-32-bytes"

    # Cookie 設定（テスト用のカスタマイズ）
    config.auth.cookie_name = "access_token"
    config.auth.cookie_secure = False  # HTTP でテスト可能に（本番では True）
    config.auth.cookie_httponly = True
    config.auth.cookie_samesite = "lax"

    # Note: enable_bearer と enable_cookie はデフォルトで True なので設定不要

    return config


@pytest.fixture
def clean_task_logs(setup_db_manager_tables):
    from repom.database import get_reusable_sync_transaction

    from fast_domain.invoke.models import TaskLog

    def clear_rows():
        with get_reusable_sync_transaction() as session:
            session.query(TaskLog).delete(synchronize_session=False)

    clear_rows()
    yield
    clear_rows()


@pytest.fixture
def clean_error_logs(setup_db_manager_tables):
    from repom.database import get_reusable_sync_transaction

    from fast_domain.errorlog.models import ErrorLog

    def clear_rows():
        with get_reusable_sync_transaction() as session:
            session.query(ErrorLog).delete(synchronize_session=False)

    clear_rows()
    yield
    clear_rows()


@pytest.fixture
def isolated_registry():
    from fast_domain.ai import registry

    saved = dict(registry._REGISTRY)
    saved_resources = dict(registry._RESOURCES)
    registry.clear_registry()
    yield
    registry._REGISTRY.clear()
    registry._REGISTRY.update(saved)
    registry._RESOURCES.clear()
    registry._RESOURCES.update(saved_resources)
