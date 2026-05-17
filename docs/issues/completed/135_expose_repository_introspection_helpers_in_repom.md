# Issue: BaseRepository introspection ヘルパーを repom 側に公開する

## ステータス
- **作成日**: 2026-05-17
- **優先度**: 中
- **複雑度**: 低

## 問題説明

[src/fast_domain/dependencies.py:22-47](../../../src/fast_domain/dependencies.py#L22-L47) は、`BaseRepository[Model]` 形式の Generic 宣言から model class を取り出し、Pattern A / Pattern B の `__init__` シグネチャを判定してリポジトリインスタンスを生成するロジックを実装している。

```python
def get_model_from_repository_class(repository_class: type) -> Type:
    if hasattr(repository_class, "__orig_bases__"):
        for base in repository_class.__orig_bases__:
            args = get_args(base)
            if args:
                return args[0]
    raise TypeError(...)

def is_pattern_a_repository(repository_class: type) -> bool:
    from repom import BaseRepository
    return repository_class.__init__ is BaseRepository.__init__

def create_repository_instance(repository_class: type, session):
    if is_pattern_a_repository(repository_class):
        model = get_model_from_repository_class(repository_class)
        return repository_class(model, session)
    return repository_class(session=session)
```

これは「`BaseRepository.__init__` が `(model, session)` 形式（Pattern A）か、サブクラスで上書きされた `(session=...)` 形式（Pattern B）か」という、repom 側の repository pattern に関する知識である。

### 問題点

- repository pattern の判定基準（`__init__ is BaseRepository.__init__`）は repom 側の実装詳細に依存している。repom 側の repository ベースクラスが変更されると fast-domain 側のこの判定が壊れる。
- 他 consumer (mine-py 等) で同等のことをやる場合、同じコードを再実装するか fast-domain からインポートするしかない。「repom 利用者なのに fast-domain にだけある」のは依存方向として不自然。
- [src/fast_domain/endpoints/base.py:217-239](../../../src/fast_domain/endpoints/base.py#L217-L239) や [src/fast_domain/dependencies.py:123-183](../../../src/fast_domain/dependencies.py#L123-L183) で繰り返し `create_repository_instance` を呼んでおり、利用が限定的でない。

## 期待される動作

repom 側で次の API を public にする:

```python
# repom/repositories/__init__.py（提案）
def get_model_from_repository_class(repository_class: type) -> type: ...
def create_repository_instance(repository_class: type, session) -> BaseRepository: ...
```

fast-domain は `repom.repositories` から import するだけになる:

```python
# src/fast_domain/dependencies.py
from repom.repositories import (
    create_repository_instance,
    get_model_from_repository_class,
)
```

`is_pattern_a_repository` は内部判定なので公開不要（repom 側の private 実装にする）。

## 実装計画

1. repom 側 proposal を起票し、以下を合意:
   - `get_model_from_repository_class(repo_cls)` の public 化
   - `create_repository_instance(repo_cls, session)` の public 化（Pattern A/B 自動判定込み）
   - async session でも同じ API で動くこと（現状 fast-domain 側は sync session 前提で書かれているが、利用箇所では async でも create している）
2. repom 側変更がリリースされた後、fast-domain で:
   - [src/fast_domain/dependencies.py:22-47](../../../src/fast_domain/dependencies.py#L22-L47) の 3 関数を repom からの import に置換
   - `is_pattern_a_repository` の参照を撤去（repom 側で内部化）
3. [src/fast_domain/endpoints/base.py](../../../src/fast_domain/endpoints/base.py) と関連 endpoint デコレータが新 import path を使うように調整
4. テスト:
   - Pattern A repository / Pattern B repository それぞれに対する create 動作を既存テストで確認
   - `uv run pytest tests/unit_tests/endpoints` を通す

## 完了基準

- `get_model_from_repository_class` / `create_repository_instance` が repom から import できる
- fast-domain 側で同名関数が定義されていない（repom からの再エクスポートのみ、または完全削除）
- `BaseRepository.__init__` への直接参照が fast-domain 側に残っていない
- 既存の endpoint デコレータ（list/read/create/update/delete）が変わらず動作する
- `uv run pytest` が green

## 関連ドキュメント

- fast-domain: [src/fast_domain/dependencies.py](../../../src/fast_domain/dependencies.py)
- fast-domain: [src/fast_domain/endpoints/base.py](../../../src/fast_domain/endpoints/base.py)
- fast-domain: [docs/guides/decorators/README.md](../../guides/decorators/README.md)
- fast-domain: [docs/guides/repository_pattern_guide.md](../../guides/repository_pattern_guide.md)
- 起票予定 proposal: `docs/proposals/028_repom_expose_repository_introspection_helpers.md`
