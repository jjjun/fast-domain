"""テスト用: @task(log=False) の検証"""
from invoke import task


@task(log=False)
def test_log_false(c):
    """log=False でテスト"""
    print("This is a test task with log=False")


@task
def test_no_args(c):
    """通常のタスク"""
    print("This is a normal task")


if __name__ == "__main__":
    pass
