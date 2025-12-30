from invoke import task


@task
def nested_clean(ctx):
    """サブディレクトリのクリーンアップ"""
    ctx.run("echo nested clean")
