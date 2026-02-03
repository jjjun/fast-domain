"""データベース関連のタスク"""
from repom.scripts.db_backup import main as db_backup_main
from repom.scripts.db_sync_master import main as db_sync_master_main
from invoke import task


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
    print("Resetting database...")
    c.run("poetry run alembic downgrade base", pty=False)
    c.run("poetry run alembic upgrade head", pty=False)
    print("Database reset complete!")


@task
def reset(c):
    """データベースをリセット（全テーブル削除＋再マイグレーション）"""
    _exec_reset(c)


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
