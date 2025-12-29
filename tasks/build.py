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


@task
def build(c):
    """パッケージをビルド"""
    print("Building package...")
    c.run("poetry build", pty=False)
    print("Build complete! Check dist/ directory")


@task
def publish(c, repository=None):
    """パッケージを公開

    Args:
        repository: リポジトリ名（指定しない場合は PyPI）
    """
    cmd = "poetry publish"
    if repository:
        cmd += f" -r {repository}"

    print(f"Publishing package: {cmd}")
    c.run(cmd, pty=False)
    print("Package published!")
