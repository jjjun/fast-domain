# Issue: auth DynamicDependency 機構の置換検討と撤去

## ステータス
- **作成日**: 2026-05-06
- **優先度**: 中
- **複雑度**: 高

## 背景

`docs/issues/active/118_auth_refactoring_jwt_ops_followup.md` の follow-up。

#118 では `get_current_verified_user` など未使用 dependency を削除し、auth router の
import-time 構築も遅延 factory 方式へ寄せた。一方で `backend.py` の
`DynamicDependency` 機構は FastAPI Users dependency signature と既存 test fixture への影響が
大きいため、別 issue として切り出す判断にした。

## 問題説明

`src/fast_domain/auth/backend.py` は現在、以下の組み合わせで FastAPI dependency を提供している。

- `_fastapi_users` / `_auth_backends` / `_current_*_dependency` の module global
- `configure_auth()` による dependency callable 再構築
- `DynamicDependency.refresh()` による `__signature__` 差し替え
- `DynamicDependency.__call__()` による runtime dispatch

この設計は、config が後から変わるテストや router 構築タイミングを吸収できる一方で、
グローバル状態と signature mutation に依存しており、挙動を追いづらい。

主な懸念:

- テスト間で config / dependency 状態が漏れるリスクがある
- FastAPI dependency override の対象が読み取りづらい
- `inspect.isawaitable` 判定を runtime dispatch で持ち続けている
- `configure_auth()` の呼び出しタイミングが endpoint / router / import の境界にまたがりやすい

## 期待される動作

- 既存 endpoint の認証・認可挙動は維持する
- FastAPI Users の `current_user(...)` dependency signature が OpenAPI / FastAPI DI で壊れない
- テスト fixture から auth dependency override しやすい
- module global の可変状態を減らす
- `configure_auth()` の責務と呼び出しタイミングを明確にする

## 実装計画

1. `docs/guides/auth/README.md` と `docs/guides/testing/README.md` を確認する。
2. 現行 dependency 利用箇所を棚卸しする。
   - `get_current_user`
   - `get_current_active_user`
   - `get_optional_user`
   - `require_admin`
   - `require_user`
   - `get_current_user_with_role(...)`
   - `auth.decorators.require_role`
   - `fast_domain.testing` / `tests/conftest.py` の auth fixture
3. 置換方針を比較する。
   - A: endpoint / dependency factory から `get_fastapi_users().current_user(...)` を直接取得する
   - B: app setup / router factory で dependency callable を固定し、module global proxy を廃止する
   - C: lightweight provider class に状態を閉じ込め、test fixture から差し替える
4. 小さな compatibility test を先に追加する。
   - unauthenticated: 401
   - regular user: admin endpoint 403
   - admin user: admin endpoint 200
   - optional user: anonymous / authenticated の両方
   - `app.dependency_overrides` が期待通り効くこと
5. 選んだ方針で `DynamicDependency` を撤去または最小化する。
6. auth router / decorators / testing helper の import と override 契約を整える。

## 完了基準

- `DynamicDependency` が削除されている、または責務が明確な最小実装に縮小されている
- `current_user` / `current_active_user` / `current_user_optional` の提供経路が明確になっている
- `configure_auth()` の呼び出しタイミングが router 構築または app setup に限定されている
- 既存の auth endpoint / cookie / optional auth / decorator integration tests が green
- auth testing helper が既存利用者に対して互換性を維持している
- `poetry run invoke auth.status` / `poetry run invoke auth.doctor` が引き続き動作する
- 置換方針と残した互換性判断が issue または guide に記録されている

## スコープ外

- `src/fast_domain/auth/api/routes.py` の endpoint 単位分割は #120 で扱う
- auth endpoint の path / schema / policy 変更は行わない
- FastAPI Users 以外の auth backend への差し替えは行わない

## 関連ドキュメント

- [docs/guides/auth/README.md](../../guides/auth/README.md)
- [docs/guides/testing/README.md](../../guides/testing/README.md)
- [#118 auth リファクタリング follow-up](./118_auth_refactoring_jwt_ops_followup.md)
- [#120 auth API routes の endpoint 単位分割](./120_auth_api_routes_endpoint_split.md)
