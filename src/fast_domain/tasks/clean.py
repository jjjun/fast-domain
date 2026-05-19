"""クリーンアップタスク"""
import shutil
from pathlib import Path

from fast_domain.invoke import task


def _exec_pycache(c):
    """__pycache__ ディレクトリを削除（実装部分）"""
    print("Removing __pycache__ directories...")
    count = 0
    for path in Path(".").rglob("__pycache__"):
        if path.is_dir():
            shutil.rmtree(path)
            count += 1
    print(f"Removed {count} __pycache__ directories")


@task
def pycache(c):
    """__pycache__ ディレクトリを削除（DB接続不要）"""
    _exec_pycache(c)


def _exec_pytest_cache(c):
    """.pytest_cache を削除（実装部分）"""
    print("Removing .pytest_cache...")
    cache_dir = Path(".pytest_cache")
    if cache_dir.exists():
        shutil.rmtree(cache_dir)
        print(".pytest_cache removed")
    else:
        print(".pytest_cache not found")


@task
def pytest_cache(c):
    """.pytest_cache を削除（DB接続不要）"""
    _exec_pytest_cache(c)


def _exec_coverage(c):
    """カバレッジレポートを削除（実装部分）"""
    print("Removing coverage reports...")
    htmlcov = Path("htmlcov")
    coverage_file = Path(".coverage")

    if htmlcov.exists():
        shutil.rmtree(htmlcov)
        print("htmlcov/ removed")

    if coverage_file.exists():
        coverage_file.unlink()
        print(".coverage removed")


@task
def coverage(c):
    """カバレッジレポートを削除（DB接続不要）"""
    _exec_coverage(c)


@task
def all(c):
    """全てのクリーンアップを実行（DB接続不要）"""
    pycache(c)
    pytest_cache(c)
    coverage(c)
    print("All cleanup tasks complete!")
