"""ネストされたディレクトリのテスト用タスク"""

from invoke import task


@task
def nested_task(c):
    """ネストされたタスク"""
    print("Running nested task...")
    c.run("echo 'Nested task executed'", hide=False)
