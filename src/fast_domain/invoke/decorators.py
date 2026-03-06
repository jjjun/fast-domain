"""カスタム invoke タスクデコレータ

fast-domain が独自に invoke の @task デコレータを拡張し、
タスク単位で TaskLog 保存の有無を制御する機能を提供します。

基本的な使用方法:

    from fast_domain.invoke import task

    @task(log=False)
    def info(c):
        '''DB接続なしで実行（TaskLog保存しない）'''
        pass

    @task
    def setup(c):
        '''従来どおり実行（TaskLog保存する）'''
        pass
"""

from typing import Any, Callable, Optional, Union
from invoke import task as _invoke_task


def task(
    func: Optional[Callable] = None,
    *,
    log: bool = True,
    name: Optional[str] = None,
    aliases: Optional[tuple] = None,
    positional: Optional[list] = None,
    optional: Optional[list] = None,
    default: bool = False,
    auto_shortflags: bool = True,
    help: Optional[str] = None,
    pre: Optional[list] = None,
    post: Optional[list] = None,
    autoprint: bool = False,
    iterable: bool = False,
    incrementable: bool = False,
    **kwargs: Any,
) -> Union[Callable, Any]:
    """fast-domain カスタム task デコレータ

    invoke の @task デコレータを拡張し、タスク単位で TaskLog への保存を制御します。

    Args:
        func (Callable, optional): デコレータされる関数（@task 形式の場合）
        log (bool): TaskLog へ保存するか（デフォルト: True）
            - True: TaskLog に保存（デフォルト、従来の挙動）
            - False: TaskLog に保存しない（DB接続不要）

        name (str): タスク名（デフォルト: 関数名）
        aliases (tuple): タスクのエイリアス
        positional (list): positional CLI arguments
        optional (list): optional CLI arguments
        default (bool): デフォルトタスクかどうか
        auto_shortflags (bool): 短縮フラグを自動生成するか
        help (str): ヘルプテキスト
        pre (list): タスク実行前のタスクリスト
        post (list): タスク実行後のタスクリスト
        autoprint (bool): 結果を自動出力するか
        iterable (bool): 複数回実行可能か
        incrementable (bool): 増分実行可能か
        **kwargs: その他の invoke.task パラメータ

    Returns:
        Callable: デコレータ関数、または装飾済みタスク

    Raises:
        TypeError: invoke が認識しないパラメータが渡された場合

    Examples:
        # DB接続が不要な情報表示タスク
        @task(log=False)
        def info(c):
            print("System information")

        # 通常のセットアップタスク（TaskLog保存）
        @task
        def setup(c):
            c.run("poetry install")

        # 標準 invoke パラメータとの併用
        @task(log=False, name="my-info", help="Display information")
        def info_task(c):
            pass
    """

    def decorator(function: Callable) -> Any:
        # invoke 標準パラメータを整理
        invoke_params = {
            "name": name,
            "aliases": aliases,
            "positional": positional,
            "optional": optional,
            "default": default,
            "auto_shortflags": auto_shortflags,
            "help": help,
            "pre": pre,
            "post": post,
            "autoprint": autoprint,
            "iterable": iterable,
            "incrementable": incrementable,
        }

        # None 値を除外（invoke は明示的な None を拒否する場合がある）
        invoke_params = {k: v for k, v in invoke_params.items() if v is not None}

        # その他の invoke パラメータをマージ
        invoke_params.update(kwargs)

        # 元の invoke @task でデコレータを適用
        task_obj = _invoke_task(**invoke_params)(function)

        # カスタム属性を付与
        # skip_tracking=True の場合、TrackedExecutor は TaskLog 操作をスキップ
        task_obj.skip_tracking = (not log)

        return task_obj

    # @task または @task(...) の両方に対応
    if func is not None:
        # @task 形式（パラメータなし）
        return decorator(func)
    else:
        # @task(...) 形式（パラメータあり）
        return decorator

