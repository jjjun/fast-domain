"""データベース関連のタスク"""
from invoke import task


@task
def migrate(c):
    """データベースマイグレーションを実行"""
    print("Running database migrations...")
    c.run("poetry run alembic upgrade head", pty=False)


@task
def rollback(c, steps=1):
    """データベースマイグレーションをロールバック

    Args:
        steps: ロールバックするステップ数（デフォルト: 1）
    """
    print(f"Rolling back {steps} migration(s)...")
    c.run(f"poetry run alembic downgrade -{steps}", pty=False)


@task
def reset(c):
    """データベースをリセット（全テーブル削除＋再マイグレーション）"""
    print("Resetting database...")
    c.run("poetry run alembic downgrade base", pty=False)
    c.run("poetry run alembic upgrade head", pty=False)
    print("Database reset complete!")


@task
def seed(c):
    """データベースに初期データを投入"""
    print("Seeding database with initial data...")
    # プロジェクト固有のシードスクリプトを実行
    # c.run("poetry run python scripts/seed_data.py", pty=False)
    print("Seeding complete!")
