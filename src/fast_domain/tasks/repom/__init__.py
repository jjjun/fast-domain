"""repom 関連の汎用タスク（データベース操作、マイグレーション、バックアップなど）"""
from repom.scripts.db_backup import main as db_backup_main
from repom.scripts.db_restore import main as db_restore_main
from repom.scripts.db_sync_master import main as db_sync_master_main
from repom.scripts.alembic_init import main as alembic_init_main
from repom.scripts.alembic_reset import main as alembic_reset_main
from repom.scripts.repom_info import display_config as _display_repom_info
from fast_domain.invoke import task


def _exec_migrate(c):
    """データベースマイグレーションを実行（実装部分）"""
    print("Running database migrations...")
    c.run("poetry run alembic upgrade head", pty=False)


@task(track=True)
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


@task(track=True)
def rollback(c, steps=1):
    """データベースマイグレーションをロールバック

    Args:
        steps: ロールバックするステップ数（デフォルト: 1）
    """
    _exec_rollback(c, steps)


def _exec_reset(c):
    """データベースをリセット（実装部分）"""
    pass


@task(track=True)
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


@task(track=True)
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


@task(track=True)
def reset_migration(c, message="init"):
    """マイグレーションをリセット（テーブル・ファイル削除 + 初期マイグレーション作成・適用）"""
    _exec_reset_migration(c, message=message)


def _exec_backup():
    """データベースのバックアップを実行する（実装部分）"""
    db_backup_main()


@task(track=True)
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


@task(track=True)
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


if __name__ == "__main__":
    pass
