"""repom 関連の汎用タスク（データベース操作、マイグレーション、バックアップなど）"""
import importlib
from pathlib import Path
from typing import Optional, Type

from invoke import Exit
from repom import BaseRepository
from repom.alembic.setup import AlembicSetup
from repom.config import config as repom_config
from repom.scripts.alembic_init import main as alembic_init_main
from repom.scripts.db_backup import main as db_backup_main
from repom.scripts.db_restore import main as db_restore_main
from repom.scripts.db_sync_master import main as db_sync_master_main
from repom.scripts.debug_repository_queries import debug_repository_queries
from repom.scripts.list_models import list_models as _list_models_impl
from repom.scripts.repom_info import display_config as _display_repom_info

from fast_domain.config import config as fast_domain_config
from fast_domain.invoke import task

_PRODUCTION_EXEC_ENVS = {"prod", "production"}


def _exec_migrate(c):
    """データベースマイグレーションを実行（実装部分）"""
    print("Running database migrations...")
    c.run("uv run alembic upgrade head", pty=False)


@task()
def migrate(c):
    """データベースマイグレーションを実行"""
    _exec_migrate(c)


def _exec_rollback(c, steps=1):
    """データベースマイグレーションをロールバック（実装部分）

    Args:
        c: invoke Context
        steps: ロールバックするステップ数（デフォルト: 1）
    """
    print(f"Rolling back {steps} migration(s)...")
    c.run(f"uv run alembic downgrade -{steps}", pty=False)


@task()
def rollback(c, steps=1):
    """データベースマイグレーションをロールバック

    Args:
        steps: ロールバックするステップ数（デフォルト: 1）
    """
    _exec_rollback(c, steps)


def _exec_alembic_setup(c, message="init"):
    """alembic 管理の初期化（実装部分）"""
    # repom の alembic_init を使用
    alembic_init_main()

    # 初期マイグレーションファイルを作成
    print("\nCreating initial migration file...")
    c.run(f"uv run alembic revision --autogenerate -m \"{message}\"", pty=False)

    # マイグレーションを適用
    print("\nApplying migrations...")
    c.run("uv run alembic upgrade head", pty=False)

    print("\n[OK] Alembic setup complete!")


@task()
def alembic_setup(c, message="init"):
    """alembic 管理を初期化（alembic.ini 作成 + 初期マイグレーション生成）"""
    _exec_alembic_setup(c, message=message)


def _print_reset_migration_plan(ini_path, setup, message):
    version_table = setup.version_table or "alembic_version"
    if setup.version_table_schema:
        version_table = f"{setup.version_table_schema}.{version_table}"
    versions_dirs = ", ".join(str(versions_dir) for versions_dir in setup.versions_dirs)

    print("repom.reset-migration is destructive and development-only.")
    print("No changes were made. Re-run with --execute to perform these steps:")
    print()
    print(f"Alembic config: {ini_path}")
    print(f"Version table: {version_table}")
    print(f"Version directories: {versions_dirs}")
    print()
    print("1. Reset Alembic state through repom (drops migration state and files).")
    print(
        "2. Create a new initial migration: "
        f'uv run alembic -c "{ini_path}" revision --autogenerate -m "{message}"'
    )
    print(f'3. Apply migrations: uv run alembic -c "{ini_path}" upgrade head')


def _refuse_reset_migration_in_production():
    exec_env = str(getattr(fast_domain_config, "exec_env", "") or "").strip().lower()
    if exec_env in _PRODUCTION_EXEC_ENVS:
        print(
            "Error: repom.reset-migration is development-only and refuses to run "
            f"when config.exec_env is {exec_env!r}."
        )
        print("No destructive work was performed.")
        raise Exit(code=1)


def _resolve_reset_migration_ini(ini):
    ini_path = Path(ini) if ini else Path(repom_config.root_path) / "alembic.ini"
    if not ini_path.is_file():
        print(f"Error: Alembic config file not found: {ini_path}")
        print("No destructive work was performed.")
        raise Exit(code=1)
    return ini_path


def _exec_reset_migration(c, message="init", execute=False, ini=None):
    """マイグレーションをリセット（実装部分）"""
    _refuse_reset_migration_in_production()

    ini_path = _resolve_reset_migration_ini(ini)

    # repom の AlembicSetup を直接呼び出す（テーブル削除 + ファイル削除）。
    # alembic_reset.main() は自前で argv を parse するため、invoke の argv が
    # 渡ると "unrecognized arguments" で失敗する。
    setup = AlembicSetup.from_ini(ini_path, repom_config.db_url)

    if not execute:
        _print_reset_migration_plan(ini_path, setup, message)
        return

    setup.reset_migrations()

    # 初期マイグレーションファイルを作成
    print("\nCreating initial migration file...")
    c.run(f'uv run alembic -c "{ini_path}" revision --autogenerate -m "{message}"', pty=False)

    # マイグレーションを適用（alembic_version テーブルに値を入れる）
    print("\nApplying migrations...")
    c.run(f'uv run alembic -c "{ini_path}" upgrade head', pty=False)

    print("\n[OK] Migration reset complete!")


@task(
    help={
        "message": "Migration message for the regenerated initial revision.",
        "execute": "Actually perform the destructive development-only reset.",
        "ini": "Path to the alembic.ini to reset (default: <repom root_path>/alembic.ini).",
    },
)
def reset_migration(c, message="init", execute=False, ini=None):
    """Development-only destructive reset; dry run unless --execute is set."""
    _exec_reset_migration(c, message=message, execute=execute, ini=ini)


def _exec_backup():
    """データベースのバックアップを実行する（実装部分）"""
    db_backup_main()


@task(
    track=True,
    api_enabled=True,
    arq_cron={"hour": 12, "minute": 0, "timeout": 900},
)
def backup(c):
    """データベースのバックアップを実行する"""
    _exec_backup()


def _exec_restore():
    """データベースのリストアを実行する（実装部分）"""
    db_restore_main()


@task(track=True)
def restore(c):
    """データベースのリストアを実行する"""
    _exec_restore()


def _exec_master_data_sync():
    """マスターデータを同期（実装部分）"""
    db_sync_master_main()


@task(track=True, api_enabled=True, arq_cron={"hour": 12, "minute": 2})
def master_data_sync(c):
    """マスターデータを同期（Upsert）"""
    _exec_master_data_sync()


def _exec_info():
    """repom 設定情報の表示（実装部分）"""
    _display_repom_info()


@task
def info(c):
    """repom 設定情報を表示（DB接続不要）"""
    _exec_info()


def _exec_list_models():
    """読み込まれるモデル一覧の確認（実装部分）"""
    _list_models_impl()


@task
def list_models(c):
    """読み込まれるモデル一覧の確認（DB接続不要）

    repom.utility.load_models() で読み込まれるモデルの一覧を表示します。
    """
    _exec_list_models()


def _import_repository_class(fqcn: str) -> Type[BaseRepository]:
    """完全修飾クラス名からリポジトリクラスをインポート

    Args:
        fqcn: 完全修飾クラス名 (例: "fast_domain.invoke.repository.TaskLogRepository")

    Returns:
        Type[BaseRepository]: リポジトリクラス

    Raises:
        ValueError: インポートに失敗した場合
    """
    try:
        module_path, class_name = fqcn.rsplit('.', 1)
        module = importlib.import_module(module_path)
        repo_class = getattr(module, class_name)

        # BaseRepository のサブクラスか確認
        if not issubclass(repo_class, BaseRepository):
            raise ValueError(f"{class_name} is not a subclass of BaseRepository")

        return repo_class
    except (ValueError, AttributeError, ImportError) as e:
        raise ValueError(f"Failed to import repository class '{fqcn}': {e}")


def _exec_debug_repository(repo_class: Optional[Type[BaseRepository]]):
    """リポジトリのパフォーマンスを調査（実装部分）"""
    if repo_class is None:
        print()
        print("=" * 70)
        print("[WARN] 使い方ガイド")
        print("=" * 70)
        print()
        print("--repo パラメータでリポジトリを指定してください:")
        print()
        print("   uv run invoke repom.debug-repository \\")
        print('     --repo="fast_domain.invoke.repository.TaskLogRepository"')
        print()
        print("=" * 70)
        return

    debug_repository_queries(repo_class)


@task
def debug_repository(c, repo=None):
    """リポジトリのパフォーマンスを調査（find/to_dict のクエリログ表示）

    Args:
        repo: 完全修飾クラス名 (例: "fast_domain.invoke.repository.TaskLogRepository")
    """
    if repo:
        try:
            repo_class = _import_repository_class(repo)
            print(f"[OK] Repository loaded: {repo}")
            print()
        except ValueError as e:
            print(f"[NG] Error: {e}")
            print()
            print("例:")
            print('  uv run invoke repom.debug-repository --repo="fast_domain.invoke.repository.TaskLogRepository"')
            return
    else:
        repo_class = None

    _exec_debug_repository(repo_class)


if __name__ == "__main__":
    pass
