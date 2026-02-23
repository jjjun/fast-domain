"""データベース関連のタスク"""
from repom.scripts.db_backup import main as db_backup_main
from repom.scripts.db_sync_master import main as db_sync_master_main
from repom.scripts.alembic_init import main as alembic_init_main
from repom.scripts.alembic_reset import main as alembic_reset_main
from repom.postgres.manage import generate as pg_generate
from repom.postgres.manage import start as pg_start
from repom.postgres.manage import stop as pg_stop
from repom.postgres.manage import remove as pg_remove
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
    pass


@task
def reset(c):
    """データベースをリセット（全テーブル削除＋再マイグレーション）"""
    _exec_reset(c)


def _exec_alembic_setup(c, message="init"):
    """alembic 管理の初期化（実装部分）"""
    # repom の alembic_init を使用
    alembic_init_main()

    # 初期マイグレーションファイルを作成
    print("\nCreating initial migration file...")
    c.run(f"poetry run alembic revision --autogenerate -m \"{message}\"", pty=False)

    # マイグレーションを適用
    print("\nApplying migrations...")
    c.run("poetry run alembic upgrade head", pty=False)

    print("\n✓ Alembic setup complete!")


@task
def alembic_setup(c, message="init"):
    """alembic 管理を初期化（alembic.ini 作成 + 初期マイグレーション生成）"""
    _exec_alembic_setup(c, message=message)


def _exec_reset_migration(c, message="init"):
    """マイグレーションをリセット（実装部分）"""
    # repom の alembic_reset を使用（テーブル削除 + ファイル削除）
    alembic_reset_main()

    # 初期マイグレーションファイルを作成
    print("\nCreating initial migration file...")
    c.run(f"poetry run alembic revision --autogenerate -m \"{message}\"", pty=False)

    # マイグレーションを適用（alembic_version テーブルに値を入れる）
    print("\nApplying migrations...")
    c.run("poetry run alembic upgrade head", pty=False)

    print("\n✓ Migration reset complete!")


@task
def reset_migration(c, message="init"):
    """マイグレーションをリセット（テーブル・ファイル削除 + 初期マイグレーション作成・適用）"""
    _exec_reset_migration(c, message=message)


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


def _exec_postgres_generate():
    """PostgreSQL の docker-compose.yml を生成（実装部分）"""
    pg_generate()


@task
def postgres_generate(c):
    """PostgreSQL の docker-compose.yml を生成"""
    _exec_postgres_generate()


def _exec_postgres_start():
    """PostgreSQL コンテナを起動（実装部分）"""
    pg_start()


@task
def postgres_start(c):
    """PostgreSQL コンテナを起動"""
    _exec_postgres_start()


def _exec_postgres_stop():
    """PostgreSQL コンテナを停止（実装部分）"""
    pg_stop()


@task
def postgres_stop(c):
    """PostgreSQL コンテナを停止"""
    _exec_postgres_stop()


def _exec_postgres_remove():
    """PostgreSQL コンテナを削除（実装部分）"""
    pg_remove()


@task
def postgres_remove(c):
    """PostgreSQL コンテナを削除"""
    _exec_postgres_remove()


if __name__ == "__main__":
    # _exec_backup()
    pass
