# Issue: auth ドキュメント整合性確認とリファクタリング範囲整理

## ステータス
- **作成日**: 2026-03-28
- **優先度**: 高
- **複雑度**: 中

## 問題説明
`docs/guides/auth/README.md` では `require_role(...)` / `require_auth()` を auth の主要 decorator として案内している一方、旧実装の [`src/fast_domain/auth/decorators.py`](C:\Users\jj\Desktop\workspace_main\projects\fast-domain\src\fast_domain\auth\decorators.py) は認証・認可を強制していませんでした。また、旧 [`src/fast_domain/auth/backend.py`](C:\Users\jj\Desktop\workspace_main\projects\fast-domain\src\fast_domain\auth\backend.py) は backend を import 時に固定化しており、`config.auth.enable_bearer` / `config.auth.enable_cookie` の変更が app 構築や test fixture に追従しない状態でした。

さらに、auth guide と implementation check には、実装で使われていない設定名や古い説明が残っていました。auth まわりの refactor を進める前に、decorator の責務、backend の初期化タイミング、guide の説明を揃える必要があります。

## 方針
- ユーザー向け API は引き続き `@require_auth()` / `@require_role("admin")` を使える形にする
- 内部実装は FastAPI の dependency ベースで統一する
- CRUD decorator と auth decorator を併用可能にする
- `current_user` 引数がある endpoint では自動注入し、無い endpoint では check のみ行う
- auth backend は app 構築時・test 構築時の config に追従して再構成できるようにする

## 実装計画
1. `require_auth` / `require_role` を dependency ベースで enforce する
2. `current_user` 注入あり・なしの両パターンを unit / integration test で固定する
3. auth backend と `current_*` dependency を再構成可能にし、app 構築時に反映する
4. Cookie auth の skip されている統合テストを通常テストとして通る状態にする
5. auth guide / implementation check / issue 文書を現行仕様に合わせて更新する

## 完了基準
- `@require_auth()` / `@require_role(...)` が未認証時に `401`、権限不足時に `403` を返す
- `current_user` 引数の有無に応じて、自動注入または check-only の挙動になる
- Bearer / Cookie backend が import 時固定ではなく、現在の config に追従する
- Cookie auth の統合テストが skip なしで通る
- `docs/guides/auth/README.md` と `docs/guides/auth/implementation_check.md` が現行実装と一致する

## 進捗メモ
- decorator は FastAPI dependency ベースへ移行済み
- `current_user` 自動注入 / check-only の両パターンを test で固定済み
- auth backend は `configure_auth()` による再構成方式へ移行済み
- Cookie auth の skip は解消済み
- auth guide / implementation check / mine-py 向け通知メモを更新済み

## 関連ドキュメント
- [Authentication Guide](../../guides/auth/README.md)
- [Implementation Check](../../guides/auth/implementation_check.md)
- [Testing Guide](../../guides/testing/README.md)
- [docs/issues/README.md](../README.md)
