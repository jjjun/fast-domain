"""PostgreSQL Docker コンテナ管理タスク"""
from repom.postgres.manage import generate as pg_generate
from repom.postgres.manage import remove as pg_remove
from repom.postgres.manage import start as pg_start
from repom.postgres.manage import stop as pg_stop

from fast_domain.invoke import task


def _exec_generate():
    """PostgreSQL の docker-compose.yml を生成（実装部分）"""
    pg_generate()


@task
def generate(c):
    """PostgreSQL の docker-compose.yml を生成"""
    _exec_generate()


def _exec_start():
    """PostgreSQL コンテナを起動（実装部分）"""
    pg_start()


@task
def start(c):
    """PostgreSQL コンテナを起動"""
    _exec_start()


def _exec_stop():
    """PostgreSQL コンテナを停止（実装部分）"""
    pg_stop()


@task
def stop(c):
    """PostgreSQL コンテナを停止"""
    _exec_stop()


def _exec_remove():
    """PostgreSQL コンテナを削除（実装部分）"""
    pg_remove()


@task
def remove(c):
    """PostgreSQL コンテナを削除"""
    _exec_remove()


if __name__ == "__main__":
    pass
