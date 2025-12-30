"""タスク追跡のサンプル"""
import os
from invoke import task
from fast_domain.invoke import tracked_task


def my_init_callback(task_log_id, task_name):
    """初期化時のコールバック"""
    print(f"[INIT] Task started: {task_name} (ID: {task_log_id}, PID: {os.getpid()})")


def my_cleanup_callback(task_log_id, task_name):
    """クリーンアップ時のコールバック"""
    print(f"[CLEANUP] Task finishing: {task_name} (ID: {task_log_id})")


def my_done_callback(task_log_id, task_name):
    """完了時のコールバック"""
    print(f"[DONE] Task completed successfully: {task_name} (ID: {task_log_id})")


def my_error_callback(task_name, error_type, error_message, tb_message):
    """エラー時のコールバック"""
    print(f"[ERROR] Task failed: {task_name}")
    print(f"Error type: {error_type}")
    print(f"Error message: {error_message}")


@task
@tracked_task(
    on_init=my_init_callback,
    on_cleanup=my_cleanup_callback,
    on_done=my_done_callback,
    on_error=my_error_callback,
)
def simple_tracked(c):
    """シンプルな追跡タスク（標準出力を記録）"""
    print("Starting simple tracked task...")
    c.run("echo 'Hello from tracked task'", pty=False)
    print("Simple tracked task completed!")
