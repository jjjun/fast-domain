"""カスタム invoke タスクデコレータ

fast-domain が独自に invoke の @task デコレータを拡張し、
タスク単位で TaskLog 保存の有無と API 公開可否を制御する機能を提供します。

基本的な使用方法:

    from fast_domain.invoke import task

    @task  # デフォルト: DB 追跡しない（track=False）、API非公開（api_enabled=False）
    def info(c):
        '''DB接続なしで実行'''
        pass

    @task(track=True)  # DB に追跡記録する
    def migrate(c):
        '''セットアップ実行、TaskLog保存'''
        pass

    @task(track=True, api_enabled=True)  # API 経由でも実行可能
    def backup(c):
        '''バックアップ実行、TaskLog保存、API公開'''
        pass
"""

from collections.abc import Iterable
from typing import Any, Callable, Optional, Union

from invoke import Task as _InvokeTask
from invoke import task as _invoke_task

from fast_domain.invoke.schedule import parse_window_seconds


class _ArgumentAliasTask(_InvokeTask):
    """Invoke task that adds alternate option names for selected arguments."""

    def __init__(self, *args, argument_aliases: dict[str, tuple[str, ...]], **kwargs):
        self.argument_aliases = argument_aliases
        super().__init__(*args, **kwargs)

    def arg_opts(self, name, default, taken_names):
        options = super().arg_opts(name, default, taken_names)
        aliases = self.argument_aliases.get(name, ())
        if aliases:
            names = options["names"]
            if self.auto_shortflags and len(names) > 1:
                options["names"] = [names[0], *aliases, *names[1:]]
            else:
                options["names"] = [*names, *aliases]
        return options


def task(
    func: Optional[Callable] = None,
    *,
    track: bool = False,
    api_enabled: bool = False,
    item_scoped: bool = False,
    arq_cron: Optional[dict[str, Any]] = None,
    arq_random: Optional[dict[str, Any]] = None,
    arq_job: Optional[dict[str, Any]] = None,
    expected_outcome: Optional[dict[str, Any]] = None,
    resource: str | Iterable[str] | None = None,
    resource_policy: str | None = None,
    remote_resource_acknowledged_completion: bool = False,
    argument_aliases: Optional[dict[str, tuple[str, ...]]] = None,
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

    invoke の @task デコレータを拡張し、タスク単位で TaskLog への保存と
    API 公開可否を制御します。

    デフォルトでは DB に追跡記録せず、API にも公開しません。

    Args:
        func (Callable, optional): デコレータされる関数（@task 形式の場合）
        track (bool): DB に追跡記録するか（デフォルト: False）
            - False: DB に記録しない（デフォルト、DB接続不要）
            - True: DB に記録する（TaskLog を作成・更新）

        api_enabled (bool): API 経由での実行を許可するか（デフォルト: False）
            - False: API に公開しない（デフォルト、CLI のみ）
            - True: API 一覧に表示、API 経由で実行可能

        arq_cron (dict, optional): Arq cron 登録用 metadata
            - 例: {"hour": 3, "minute": 0}
            - 使用時は invoke Task -> Arq cron bridge で解釈される

        arq_random (dict, optional): Arq random-window schedule metadata
            - Example: {"runs": 5, "window": "1d"}
            - Mutually exclusive with arq_cron.

        arq_job (dict, optional): API async 実行用 Arq job metadata
            - 例: {"timeout": 900, "max_tries": 1}
            - 使用時は invoke Task -> Arq on-demand job bridge で解釈される

        name (str): タスク名（デフォルト: 関数名）
        aliases (tuple): タスクのエイリアス
        argument_aliases (dict): function argument names mapped to extra CLI option names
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
        # DB接続が不要な情報表示タスク（デフォルト）
        @task
        def info(c):
            print("System information")

        # DB操作が必要なセットアップタスク
        @task(track=True)
        def migrate(c):
            c.run("uv run alembic upgrade head")

        # API 経由でも実行可能なバックアップタスク
        @task(track=True, api_enabled=True)
        def backup(c):
            c.run("uv run backup-command")

        # 標準 invoke パラメータとの併用
        @task(track=True, api_enabled=True, name="db-migrate", help="Run database migrations")
        def migrate_task(c):
            pass
    """

    def decorator(function: Callable) -> Any:
        if arq_cron is not None and arq_random is not None:
            raise TypeError("arq_cron and arq_random are mutually exclusive")

        normalized_arq_cron = _normalize_arq_cron(arq_cron)
        normalized_arq_random = _normalize_arq_random(arq_random)
        normalized_arq_job = _normalize_arq_job(arq_job)
        normalized_expected_outcome = _normalize_expected_outcome(expected_outcome)
        resource_keys = _normalize_resource_keys(resource)
        normalized_resource_policy = _normalize_resource_policy(resource_policy, resource_keys)
        if not isinstance(remote_resource_acknowledged_completion, bool):
            raise TypeError("remote_resource_acknowledged_completion must be a bool")

        # help パラメータは別途処理（invoke が特別な型を期待するため）
        # ここでは明示的な help パラメータのみ処理し、他は invoke に委譲
        invoke_params = {
            "name": name,
            "aliases": aliases,
            "positional": positional,
            "optional": optional,
            "default": default,
            "auto_shortflags": auto_shortflags,
            # help は after で設定するため、ここでは除外
            "pre": pre,
            "post": post,
            "autoprint": autoprint,
            "iterable": iterable,
            "incrementable": incrementable,
        }

        # None 値を除外（invoke は明示的な None を拒否する場合がある）
        invoke_params = {k: v for k, v in invoke_params.items() if v is not None}

        # その他の invoke パラメータをマージ（help 除外）
        other_params = {k: v for k, v in kwargs.items() if k != 'help' and v is not None}
        invoke_params.update(other_params)

        # 元の invoke @task でデコレータを適用
        if argument_aliases:
            task_obj = _ArgumentAliasTask(
                function,
                argument_aliases=argument_aliases,
                **invoke_params,
            )
        else:
            task_obj = _invoke_task(**invoke_params)(function)

        # help パラメータを直接設定（文字列の場合）
        if help is not None:
            task_obj.help = help

        # カスタム属性を付与
        # should_track=True の場合のみ、TrackedExecutor は TaskLog 操作を実行
        task_obj.should_track = track

        # api_enabled=True の場合のみ、API 一覧・実行の対象となる
        task_obj.api_enabled = api_enabled
        task_obj.item_scoped = item_scoped
        task_obj.arq_cron = normalized_arq_cron
        task_obj.arq_random = normalized_arq_random
        task_obj.arq_job = normalized_arq_job
        task_obj.expected_outcome = normalized_expected_outcome
        task_obj.resource_keys = resource_keys
        task_obj.resource_policy = normalized_resource_policy
        task_obj.remote_resource_acknowledged_completion = remote_resource_acknowledged_completion

        return task_obj

    # @task または @task(...) の両方に対応
    if func is not None:
        # @task 形式（パラメータなし）
        return decorator(func)
    else:
        # @task(...) 形式（パラメータあり）
        return decorator


def _normalize_arq_cron(arq_cron: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if arq_cron is None:
        return None

    if not isinstance(arq_cron, dict):
        raise TypeError("arq_cron must be a dict when provided")

    allowed_keys = {"name", "hour", "minute", "timeout", "max_tries", "parameters"}
    unknown_keys = set(arq_cron.keys()) - allowed_keys
    if unknown_keys:
        unknown = ", ".join(sorted(unknown_keys))
        raise TypeError(f"arq_cron contains unsupported keys: {unknown}")

    normalized = dict(arq_cron)
    if "parameters" in normalized:
        parameters = normalized["parameters"]
        if not isinstance(parameters, dict):
            raise TypeError("arq_cron parameters must be a dict when provided")
        normalized["parameters"] = dict(parameters)

    return normalized


def _normalize_arq_random(
    arq_random: Optional[dict[str, Any]],
) -> Optional[dict[str, Any]]:
    if arq_random is None:
        return None

    if not isinstance(arq_random, dict):
        raise TypeError("arq_random must be a dict when provided")

    required_keys = {"runs", "window"}
    allowed_keys = required_keys | {"parameters"}
    unknown_keys = set(arq_random.keys()) - allowed_keys
    if unknown_keys:
        unknown = ", ".join(sorted(unknown_keys))
        raise TypeError(f"arq_random contains unsupported keys: {unknown}")

    missing_keys = required_keys - set(arq_random.keys())
    if missing_keys:
        missing = ", ".join(sorted(missing_keys))
        raise TypeError(f"arq_random missing required keys: {missing}")

    runs = arq_random["runs"]
    if not isinstance(runs, int) or isinstance(runs, bool) or runs <= 0:
        raise TypeError("arq_random runs must be a positive int")

    window = arq_random["window"]
    try:
        parse_window_seconds(window)
    except (TypeError, ValueError) as exc:
        raise TypeError(f"arq_random window is invalid: {exc}") from exc

    normalized = {"runs": runs, "window": window}
    if "parameters" in arq_random:
        parameters = arq_random["parameters"]
        if not isinstance(parameters, dict):
            raise TypeError("arq_random parameters must be a dict when provided")
        normalized["parameters"] = dict(parameters)

    return normalized


def _normalize_arq_job(arq_job: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if arq_job is None:
        return None

    if not isinstance(arq_job, dict):
        raise TypeError("arq_job must be a dict when provided")

    allowed_keys = {"timeout", "max_tries"}
    unknown_keys = set(arq_job.keys()) - allowed_keys
    if unknown_keys:
        unknown = ", ".join(sorted(unknown_keys))
        raise TypeError(f"arq_job contains unsupported keys: {unknown}")

    return dict(arq_job)


def _normalize_expected_outcome(
    expected_outcome: Optional[dict[str, Any]],
) -> Optional[dict[str, Any]]:
    if expected_outcome is None:
        return None

    if not isinstance(expected_outcome, dict):
        raise TypeError("expected_outcome must be a dict when provided")

    return dict(expected_outcome)


def _normalize_resource_keys(resource: str | Iterable[str] | None) -> tuple[str, ...]:
    if resource is None:
        return ()

    if not isinstance(resource, str) and not isinstance(resource, Iterable):
        raise TypeError("resource must be a string or iterable of strings")

    values = [resource] if isinstance(resource, str) else list(resource)
    if not values:
        raise TypeError("resource must not be empty when provided")
    if any(not isinstance(value, str) or not value.strip() for value in values):
        raise TypeError("resource keys must be non-empty strings")

    return tuple(dict.fromkeys(value.strip() for value in values))


def _normalize_resource_policy(
    resource_policy: str | None,
    resource_keys: tuple[str, ...],
) -> str | None:
    if resource_policy is None:
        return None
    if resource_policy != "remote_fail_closed":
        raise TypeError("resource_policy must be 'remote_fail_closed' when provided")
    if not resource_keys:
        raise TypeError("remote_fail_closed requires at least one resource key")
    return resource_policy
