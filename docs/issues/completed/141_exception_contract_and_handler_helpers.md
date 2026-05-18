# Issue: 例外 contract と FastAPI handler helper を fast-domain に追加する

## ステータス
- **作成日**: 2026-05-18
- **完了日**: 2026-05-18
- **優先度**: 中
- **複雑度**: 中

## 取り込み判断
mine-py proposal #046 は fast-domain に取り込む価値がある。

fast-domain には既に `fast_domain.exceptions` があり、`ServiceError` / `ResourceNotFoundError` / `DuplicateResourceError` / `ValidationError` / `ExternalAPIError` / `PermissionDeniedError` が定義されている。一方で、FastAPI handler 登録と HTTP status mapping は project 側に散っており、downstream project が fast-domain 由来の例外と project 独自例外を混在 import しやすい。

例外 class と default HTTP mapping は fast-domain の共通 contract として扱うのが自然であり、project 固有例外は mapping 拡張として受け取ればよい。

## 問題説明
mine-py では `src/mine_py/exceptions.py` と `src/mine_py/api/exception_handlers.py` に、service 層例外と FastAPI handler 登録がある。

現在の問題:

- fast-domain と mine-py で同趣旨・同名に近い例外 class が重複している
- `except` / `isinstance` / route handler の対象がずれるリスクがある
- FastAPI handler 登録の定型コードを downstream project ごとに持つ必要がある
- `ConflictError` と upstream API 課金・quota 系例外が fast-domain 側にない

## 期待される動作
fast-domain に共通例外と handler helper を追加する。

候補 API:

```python
class ConflictError(ServiceError):
    """Raised when the requested operation conflicts with current state."""


class ExternalAPIPaymentRequiredError(ExternalAPIError):
    """Raised when an upstream API requires a paid plan or quota upgrade."""
```

```python
DEFAULT_EXCEPTION_STATUS_CODES: dict[type[Exception], int] = {
    ResourceNotFoundError: 404,
    PermissionDeniedError: 403,
    ConflictError: 409,
    DuplicateResourceError: 409,
    ValidationError: 422,
    ExternalAPIPaymentRequiredError: 402,
}
```

```python
def build_exception_handler(
    status_codes: Mapping[type[Exception], int] | None = None,
    *,
    include_default: bool = True,
) -> Callable[[Request, Exception], Awaitable[JSONResponse]]: ...


def register_exception_handlers(
    app: Any,
    status_codes: Mapping[type[Exception], int] | None = None,
    *,
    include_default: bool = True,
) -> None: ...


def exception_handlers_lifespan(
    status_codes: Mapping[type[Exception], int] | None = None,
    *,
    include_default: bool = True,
) -> Callable[..., Any]: ...
```

## 実装計画
1. 既存の `fast_domain.exceptions` と API error response の現行挙動を確認する。
2. `ConflictError` と `ExternalAPIPaymentRequiredError` を追加する。
3. default mapping と JSON response shape を決める。
4. FastAPI app へ handler を登録する helper を追加する。
5. project 独自例外を `status_codes` で拡張できるようにする。
6. unit test で mapping merge、handler response、登録対象を検証する。
7. 必要なら guide に downstream project 向けの導入例を追加する。

## 完了基準
- [x] fast-domain 由来の service 例外に default HTTP status mapping がある
- [x] `ConflictError` と `ExternalAPIPaymentRequiredError` が追加されている
- [x] FastAPI handler 登録 helper が project 独自 mapping を受け取れる
- [x] downstream project が mine-py 独自 handler を薄い wrapper へ縮小できる
- [x] 例外 response の shape と status code がテストされている

## 実装結果
- `fast_domain.exceptions` に `ConflictError` と `ExternalAPIPaymentRequiredError` を追加した。
- `src/fast_domain/exception_handlers.py` を追加した。
- `DEFAULT_EXCEPTION_STATUS_CODES`、`build_exception_handler`、`register_exception_handlers`、`exception_handlers_lifespan` を追加した。
- `tests/unit_tests/test_exception_handlers.py` を追加した。

## 関連ドキュメント
- `src/fast_domain/exceptions.py`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/docs/proposals/046_fast_domain_exception_contract_and_handlers.md`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/src/mine_py/exceptions.py`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/src/mine_py/api/exception_handlers.py`
