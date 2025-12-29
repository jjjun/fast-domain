"""開発支援タスク"""
from invoke import task


@task
def test(c, verbose=False, coverage=False):
    """テストを実行

    Args:
        verbose: 詳細な出力を表示
        coverage: カバレッジレポートを生成
    """
    cmd = "poetry run pytest"

    if verbose:
        cmd += " -v"

    if coverage:
        cmd += " --cov"

    print(f"Running tests: {cmd}")
    c.run(cmd, pty=False)


@task
def lint(c, fix=False):
    """コードの静的解析を実行

    Args:
        fix: 自動修正を実行
    """
    if fix:
        print("Running linters with auto-fix...")
        c.run("poetry run black .", pty=False)
        c.run("poetry run isort .", pty=False)
    else:
        print("Running linters...")
        c.run("poetry run black --check .", pty=False)
        c.run("poetry run isort --check-only .", pty=False)
        c.run("poetry run flake8 .", pty=False)


@task
def format(c):
    """コードをフォーマット（black + isort）"""
    print("Formatting code...")
    c.run("poetry run black .", pty=False)
    c.run("poetry run isort .", pty=False)
    print("Formatting complete!")


@task
def serve(c, port=8110):
    """開発サーバーを起動

    Args:
        port: ポート番号（デフォルト: 8110）
    """
    print(f"Starting development server on port {port}...")
    c.run(f"poetry run server --port {port}", pty=False)
