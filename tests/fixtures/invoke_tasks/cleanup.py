"""テスト用の cleanup タスク"""

from invoke import task


@task
def old_files(c):
    """古いファイルを削除"""
    print("Cleaning up old files...")
    c.run("echo 'Cleaned old files'", hide=False)


@task
def temp_data(c):
    """一時データを削除"""
    print("Cleaning temp data...")
    c.run("echo 'Cleaned temp data'", hide=False)


@task
def cache(c):
    """キャッシュをクリア"""
    print("Clearing cache...")
    c.run("echo 'Cache cleared'", hide=False)
