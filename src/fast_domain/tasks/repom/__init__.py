"""repom 関連の汎用タスク（データベース操作、マイグレーション、バックアップなど）"""

from pathlib import Path

from invoke import Exit
from repom.config import config as repom_config
from repom.exec_env import is_prod_exec_env
from repom.scripts.alembic_init import main as alembic_init_main
from repom.scripts.alembic_reset import (
    describe_alembic_reset,
    reset_alembic_migrations,
)
from repom.scripts.db_backup import main as db_backup_main
from repom.scripts.db_restore import main as db_restore_main
from repom.scripts.db_sync_master import main as db_sync_master_main
from repom.scripts.debug_repository_queries import debug_repository_queries_cli
from repom.scripts.list_models import list_models as _list_models_impl
from repom.scripts.repom_info import display_config as _display_repom_info

from fast_domain.invoke import task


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


def _print_reset_migration_plan(config_path, target, message):
    print("repom.reset-migration is destructive and development-only.")
    print("No changes were made. Re-run with --execute to perform these steps:")
    print()
    print(f"Reset target: {target}")
    print()
    print("1. Reset Alembic state through repom (drops migration state and files).")
    print(
        "2. Create a new initial migration: "
        f'uv run alembic -c "{config_path}" revision --autogenerate -m "{message}"'
    )
    print(f'3. Apply migrations: uv run alembic -c "{config_path}" upgrade head')


def _refuse_reset_migration_in_production():
    exec_env = str(repom_config.exec_env or "").strip().lower()
    if is_prod_exec_env(exec_env):
        print(
            "Error: repom.reset-migration is development-only and refuses to run "
            f"when config.exec_env is {exec_env!r}."
        )
        print("No destructive work was performed.")
        raise Exit(code=1)


def _exec_reset_migration(c, message="init", execute=False, ini=None):
    """マイグレーションをリセット（実装部分）"""
    _refuse_reset_migration_in_production()

    try:
        target = describe_alembic_reset(config_path=ini)
    except FileNotFoundError as exc:
        print(f"Error: {exc}")
        print("No destructive work was performed.")
        raise Exit(code=1) from None

    config_path = ini or str(Path(repom_config.root_path) / "alembic.ini")
    if not execute:
        _print_reset_migration_plan(config_path, target, message)
        return

    try:
        reset_alembic_migrations(config_path=ini, yes=True)
    except FileNotFoundError as exc:
        print(f"Error: {exc}")
        print("No destructive work was performed.")
        raise Exit(code=1) from None

    # 初期マイグレーションファイルを作成
    print("\nCreating initial migration file...")
    c.run(f'uv run alembic -c "{config_path}" revision --autogenerate -m "{message}"', pty=False)

    # マイグレーションを適用（alembic_version テーブルに値を入れる）
    print("\nApplying migrations...")
    c.run(f'uv run alembic -c "{config_path}" upgrade head', pty=False)

    print("\n[OK] Migration reset complete!")


@task(
    help={
        "message": "Migration message for the regenerated initial revision.",
        "execute": (
            "Actually perform the destructive development-only reset. "
            "Repom also asks for y confirmation when stdin is a TTY."
        ),
        "ini": "Path to the alembic.ini to reset (default: <repom root_path>/alembic.ini).",
    },
)
def reset_migration(c, message="init", execute=False, ini=None):
    """Development-only destructive reset; dry run unless --execute is set.

    Repom asks for an additional y confirmation when --execute runs on a TTY.
    """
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


def _exec_debug_repository(repo):
    """リポジトリのパフォーマンスを調査（実装部分）"""
    if not repo:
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

    module_path, separator, class_name = repo.rpartition(".")
    target = f"{module_path}:{class_name}" if separator else repo
    debug_repository_queries_cli(target=target)


@task
def debug_repository(c, repo=None):
    """リポジトリのパフォーマンスを調査（find/to_dict のクエリログ表示）

    Args:
        repo: 完全修飾クラス名 (例: "fast_domain.invoke.repository.TaskLogRepository")
    """
    try:
        _exec_debug_repository(repo)
    except (AttributeError, ImportError, ValueError) as e:
        print(f"[NG] Error: {e}")
        print()
        print("例:")
        print('  uv run invoke repom.debug-repository --repo="fast_domain.invoke.repository.TaskLogRepository"')


if __name__ == "__main__":
    pass
