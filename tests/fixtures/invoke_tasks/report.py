"""テスト用の report タスク"""

from invoke import task


@task
def generate(c):
    """レポートを生成"""
    print("Generating report...")
    c.run("echo 'Report generated'", hide=False)


@task
def send_email(c):
    """レポートをメール送信"""
    print("Sending report email...")
    c.run("echo 'Report sent'", hide=False)
