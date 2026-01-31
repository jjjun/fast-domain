"""ビルド・デプロイ関連タスク"""
from invoke import task


@task
def install(c):
    """依存パッケージをインストール"""
    print("Installing dependencies...")
    c.run("poetry install", pty=False)
    print("Dependencies installed!")


@task
def update(c):
    """依存パッケージを更新"""
    print("Updating dependencies...")
    c.run("poetry update", pty=False)
    print("Dependencies updated!")


@task
def lock(c):
    """poetry.lock を更新"""
    print("Updating poetry.lock...")
    c.run("poetry lock --no-update", pty=False)
    print("poetry.lock updated!")
