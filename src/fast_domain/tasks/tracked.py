"""タスク追跡のサンプル"""
from invoke import task


@task()
def simple_tracked(c, sample_arg=True):
    """シンプルな追跡タスク（標準出力を記録）

    タスクは自動的に TrackedExecutor により追跡されます。
    config.tasks.enable_tracking=True にする必要があります。
    """
    c.run("echo 'Hello from tracked task'", pty=False)
    print("Simple tracked task completed!")
