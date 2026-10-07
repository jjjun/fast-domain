"""FastAPI query-parameter support for repom's FilterParams

repom.FilterParams is the generic, FastAPI-agnostic base class for search
parameters. This module adds back as_query_depends(), which converts a
FilterParams subclass into a FastAPI Depends() callable. It was moved out of
repom (repom commit 911f155) because repom itself never imports fastapi.
"""

import inspect
import types
from typing import Annotated, ClassVar, Union, get_args, get_origin

import repom
from annotated_types import MaxLen
from fastapi import Query
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError


def _is_list_type(field_type: object) -> bool:
    origin = get_origin(field_type)
    if origin is list:
        return True
    if origin is Annotated:
        return _is_list_type(get_args(field_type)[0])
    if origin in (Union, types.UnionType):
        return any(_is_list_type(argument) for argument in get_args(field_type))
    return False


class FilterParams(repom.FilterParams):
    """FastAPI クエリパラメータとして使用できるフィルタパラメータ基底クラス

    このクラスを継承してカスタムフィルタパラメータを定義し、
    as_query_depends() を使用して FastAPI の Depends() と組み合わせます。

    使用例:
        class MyFilterParams(FilterParams):
            name: Optional[str] = None
            tags: Optional[List[str]] = None
            _internal_id: Optional[int] = None  # プライベート（除外される）

        @app.get("/items")
        async def get_items(filters: MyFilterParams = Depends(MyFilterParams.as_query_depends())):
            # filters を使用して検索
            items = repo.find(params=filters, limit=10)
            return items
    """
    _max_query_list_items: ClassVar[int] = 100

    # セキュリティ: クエリパラメータとして公開しないフィールド
    _excluded_from_query: set = set()

    @classmethod
    def as_query_depends(cls):
        """FilterParams を FastAPI の Query パラメータとして使用できる depends 関数に変換

        List[str] などの配列型も正しくクエリパラメータとして扱われます。

        セキュリティ:
        - _excluded_from_query に指定されたフィールドは除外されます
        - プライベートフィールド (_で始まる) は自動的に除外されます

        使用例:
            class MyFilterParams(FilterParams):
                name: Optional[str] = None
                tags: Optional[List[str]] = None
                _internal_id: Optional[int] = None  # 自動的に除外

            # または明示的に除外
            class SecureFilterParams(FilterParams):
                _excluded_from_query = {"sensitive_field"}
                public_field: Optional[str] = None
                sensitive_field: Optional[str] = None  # 除外される

            # ルートで使用
            filter_params: MyFilterParams = Depends(MyFilterParams.as_query_depends())

        Returns:
            Callable: FastAPI の Depends() で使用できる関数
        """
        # Pydantic v2 のフィールド情報を取得
        fields = cls.model_fields

        # 除外するフィールドのセット（クラス変数から取得、存在しない場合は空セット）
        excluded = set()
        if hasattr(cls, '_excluded_from_query'):
            excluded_value = getattr(cls, '_excluded_from_query')
            # ModelPrivateAttr オブジェクトの場合はデフォルト値を取得
            if hasattr(excluded_value, 'default'):
                excluded = excluded_value.default if excluded_value.default is not None else set()
            elif isinstance(excluded_value, set):
                excluded = excluded_value

        # 動的に関数のシグネチャを構築
        params = []
        annotations = {}

        for field_name, field_info in fields.items():
            # セキュリティ: プライベートフィールドと除外リストをスキップ
            if field_name.startswith('_') or field_name in excluded:
                continue

            # 型アノテーションを取得
            field_type = field_info.annotation

            # デフォルト値を Query() でラップ
            default_value = field_info.default if field_info.default is not None else None

            # description を取得（あれば）
            description = field_info.description or f"Filter by {field_name}"

            # Query() パラメータを作成
            query_options = {"description": description}
            max_length = next(
                (
                    metadata.max_length
                    for metadata in field_info.metadata
                    if isinstance(metadata, MaxLen)
                ),
                None,
            )
            if _is_list_type(field_type):
                query_options["max_length"] = (
                    max_length if max_length is not None else cls._max_query_list_items
                )
            elif max_length is not None:
                query_options["max_length"] = max_length
            query_param = Query(default_value, **query_options)

            params.append((field_name, field_type, query_param))
            annotations[field_name] = field_type

        # 動的に depends 関数を生成
        def query_depends(**kwargs):
            try:
                return cls(**kwargs)
            except ValidationError as exc:
                errors = [
                    {**error, "loc": ("query", *error["loc"])}
                    for error in exc.errors()
                ]
                raise RequestValidationError(errors) from exc

        # 関数のシグネチャを動的に設定
        sig_params = [
            inspect.Parameter(
                name=name,
                kind=inspect.Parameter.KEYWORD_ONLY,
                default=default,
                annotation=annotation
            )
            for name, annotation, default in params
        ]

        query_depends.__signature__ = inspect.Signature(
            parameters=sig_params,
            return_annotation=cls
        )
        query_depends.__annotations__ = annotations

        return query_depends
