"""Redis Docker management tasks."""

from invoke import task
from fast_domain.arq.scripts.redis import manage as redis_manage


@task
def start(c):
    """Redis を Docker で起動"""
    redis_manage.start()


@task
def stop(c):
    """Redis を Docker で停止"""
    redis_manage.stop()


@task
def remove(c):
    """Redis の Docker コンテナを削除"""
    redis_manage.remove()
