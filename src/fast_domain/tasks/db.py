"""データベース関連のタスク"""
from repom.scripts.db_backup import main as db_backup_main
from repom.scripts.db_sync_master import main as db_sync_master_main
from invoke import task

from fast_domain.alembic.manager import setup_alembic, clear_versions_dir


def _exec_migrate(c):
    """データベースマイグレーションを実行（実装部分）"""
    print("Running database migrations...")
    c.run("poetry run alembic upgrade head", pty=False)


@task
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
    c.run(f"poetry run alembic downgrade -{steps}", pty=False)


@task
def rollback(c, steps=1):
    """データベースマイグレーションをロールバック

    Args:
        steps: ロールバックするステップ数（デフォルト: 1）
    """
    _exec_rollback(c, steps)


def _exec_reset(c):
    """データベースをリセット（実装部分）"""
    pass


@task
def reset(c):
    """データベースをリセット（全テーブル削除＋再マイグレーション）"""
    _exec_reset(c)


def _exec_alembic_setup(c, message="init"):
    """alembic 管理の初期化（実装部分）"""
    # alembic.ini と versions ディレクトリをセットアップ
    if not setup_alembic():
        print("Alembic setup was skipped (already configured).")
        return

    # 初期マイグレーションファイルを作成
    print("Creating initial migration file...")
    c.run(f"poetry run alembic revision --autogenerate -m \"{message}\"", pty=False)

    # マイグレーションを適用
    print("Applying migrations...")
    c.run("poetry run alembic upgrade head", pty=False)

    print("Alembic setup complete!")


@task
def alembic_setup(c, message="init"):
    """alembic 管理を初期化（alembic.ini 作成 + 初期マイグレーション生成）"""
    _exec_alembic_setup(c, message=message)


def _exec_reset_migration(c):
    """マイグレーションファイルを全削除（実装部分）"""
    print("Clearing all migration files...")
    deleted_count = clear_versions_dir()

    if deleted_count > 0:
        print(f"\n✓ Deleted {deleted_count} migration file(s)")
        print("\nNote: You may need to run 'poetry run alembic stamp base' to reset DB migration state.")
    else:
        print("\nNo migration files to delete.")

    # マイグレーション管理テーブルを削除する処理が無い


@task
def reset_migration(c):
    """マイグレーションファイルを全削除（versions ディレクトリを空にする）"""
    _exec_reset_migration(c)


def _exec_backup():
    """データベースのバックアップを実行する（実装部分）"""
    db_backup_main()


@task
def backup(c):
    """データベースのバックアップを実行する"""
    _exec_backup()


def _exec_master_data_sync():
    """マスターデータを同期（実装部分）"""
    db_sync_master_main()


@task
def master_data_sync(c):
    """マスターデータを同期（Upsert）"""
    _exec_master_data_sync()


if __name__ == "__main__":
    # _exec_backup()
    pass
