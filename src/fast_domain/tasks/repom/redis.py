"""Redis Docker コンテナ管理タスク"""
from fast_domain.invoke import task


@task
def generate(c):
    """Redis docker-compose.yml を生成（初回実行必須）"""
    from repom.redis.manage import generate
    generate()


@task
def start(c):
    """Redis を Docker で起動"""
    from repom.redis.manage import start
    start()


@task
def stop(c):
    """Redis を Docker で停止"""
    from repom.redis.manage import stop
    stop()


@task
def remove(c):
    """Redis の Docker コンテナを削除"""
    from repom.redis.manage import remove
    remove()
