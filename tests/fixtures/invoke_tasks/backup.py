"""テスト用の backup タスク"""

from invoke import task


@task
def database(c):
    """データベースをバックアップ"""
    print("Backing up database...")
    c.run("echo 'Database backed up'", hide=False)


@task
def files(c):
    """ファイルをバックアップ"""
    print("Backing up files...")
    c.run("echo 'Files backed up'", hide=False)
