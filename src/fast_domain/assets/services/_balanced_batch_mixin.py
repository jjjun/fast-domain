from typing import Any, Generic, TypeVar

T = TypeVar("T")
R = TypeVar("R")


class BalancedBatchMixin(Generic[T, R]):
    """fetch_balanced を使ったバッチ処理の共通実装を提供する Mixin。

    継承クラスは以下の2メソッドを実装する:

    - ``_list_candidates(mode: str, limit: int) -> list[T]``
      ``mode="new"`` または ``mode="stale"`` で候補を返す。

    - ``_process_one(item: T, *, force: bool = False, **process_kwargs) -> R``
      候補を1件処理して結果を返す。
      ``force`` の意味はサービス側で定義する。
      ``force`` 概念が存在しないサービス（例: AssetVerificationService）は
      このパラメータを無視して実装してよい。
      処理側に追加 context が必要な場合は ``process_balanced(..., **process_kwargs)``
      から渡す。

    型変数 ``T`` に制約は設けていない。``list[Model]`` でも ``list[int]`` でも受け入れる。
    これにより将来 AssetVerificationService を Mixin に統合する際にも設計変更が不要になる。

    Example::

        class MyService(BalancedBatchMixin[MyModel, MyResult]):
            def _list_candidates(self, mode: str, limit: int) -> list[MyModel]:
                return self._query_candidates(mode=mode, limit=limit)

            def _process_one(self, item: MyModel, *, force: bool = False) -> MyResult:
                return self._do_process(item, force=force)

            def sync_items_balanced(self, *, limit: int, force: bool = False) -> list[MyResult]:
                return self.process_balanced(limit=limit, force=force)
    """

    def _list_candidates(self, mode: str, limit: int) -> list[T]:
        raise NotImplementedError

    def _process_one(self, item: T, *, force: bool = False, **process_kwargs: Any) -> R:
        raise NotImplementedError

    def process_balanced(
        self,
        *,
        limit: int,
        force: bool = False,
        **process_kwargs: Any,
    ) -> list[R]:
        """new と stale を balanced で取得し、全件処理して返す。"""
        from fast_domain.utils.fetch import fetch_balanced

        items = fetch_balanced(
            new_fn=lambda n: self._list_candidates("new", n),
            stale_fn=lambda n: self._list_candidates("stale", n),
            limit=limit,
        )
        return [
            self._process_one(item, force=force, **process_kwargs)
            for item in items
        ]
