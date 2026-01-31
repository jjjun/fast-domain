"""開発支援タスク"""
from invoke import task
from repom.scripts.list_models import list_models as _list_models_impl


def _exec_list_models(c):
    """読み込まれるモデル一覧の確認（実装部分）"""
    _list_models_impl()


@task
def list_models(c):
    """読み込まれるモデル一覧の確認"""
    _exec_list_models(c)
