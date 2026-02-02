"""
fast-domain プロジェクトのタスクランナー

このファイルは invoke によって自動的に読み込まれます。
fast_domain.invoke を使用してタスクを自動読み込みします。

config_hook により、親プロジェクト（mine-py など）の設定を使用できます。
親プロジェクトで config.tasks.task_directory を設定してください。
"""

from invoke import Program
from fast_domain.invoke.loader import load_tasks_from_config

# config から自動読み込み
result = load_tasks_from_config()

# invoke CLI は Collection を期待するため、Program の場合は namespace を取り出す
ns = result.namespace if isinstance(result, Program) else result
