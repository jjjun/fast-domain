"""クリーンアップタスク"""
from invoke import task
import shutil
from pathlib import Path


@task
def pycache(c):
    """__pycache__ ディレクトリを削除"""
    print("Removing __pycache__ directories...")
    count = 0
    for path in Path(".").rglob("__pycache__"):
        if path.is_dir():
            shutil.rmtree(path)
            count += 1
    print(f"Removed {count} __pycache__ directories")


@task
def pytest_cache(c):
    """.pytest_cache を削除"""
    print("Removing .pytest_cache...")
    cache_dir = Path(".pytest_cache")
    if cache_dir.exists():
        shutil.rmtree(cache_dir)
        print(".pytest_cache removed")
    else:
        print(".pytest_cache not found")


@task
def coverage(c):
    """カバレッジレポートを削除"""
    print("Removing coverage reports...")
    htmlcov = Path("htmlcov")
    coverage_file = Path(".coverage")

    if htmlcov.exists():
        shutil.rmtree(htmlcov)
        print("htmlcov/ removed")

    if coverage_file.exists():
        coverage_file.unlink()
        print(".coverage removed")


@task(pycache, pytest_cache, coverage)
def all(c):
    """全てのクリーンアップを実行"""
    print("All cleanup tasks complete!")
