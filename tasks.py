"""
fast-domain プロジェクトのタスクランナー

このファイルは invoke によって自動的に読み込まれます。
fast_domain.invoke を使用してタスクを自動読み込みします。

config_hook により、親プロジェクト（mine-py など）の設定を使用できます。
親プロジェクトで config.tasks.task_directory を設定してください。
"""

from fast_domain.invoke import load_tasks_from_config

# config から自動読み込み
ns = load_tasks_from_config()
