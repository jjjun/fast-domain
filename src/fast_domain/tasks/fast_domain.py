"""fast-domain 固有のタスク"""
from fast_domain.invoke import task
from fast_domain.scripts.fast_domain_info import display_config as _display_fast_domain_info


def _exec_info():
    """fast-domain 設定情報の表示（実装部分）"""
    _display_fast_domain_info()


@task
def info(c):
    """fast-domain 設定情報を表示（DB接続不要）"""
    _exec_info()
