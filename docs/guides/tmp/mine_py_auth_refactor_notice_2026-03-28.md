# mine-py 向け auth リファクタリング通知メモ (2026-03-28)

このメモは、`fast-domain` の auth リファクタリングによって `mine-py` 側で確認してほしい点をまとめたものです。

## 影響の要点

今回の変更で、`@require_auth()` / `@require_role(...)` は no-op ではなくなり、実際に認証・認可を enforce します。

- 未認証時は `401`
- 権限不足時は `403`
- endpoint に `current_user` 引数がある場合は自動注入
- endpoint に `current_user` 引数が無い場合は check-only

また、Bearer / Cookie backend は import 時固定ではなく、app 構築時と test 構築時の config に追従して再構成されます。

## mine-py 側で確認してほしい点

### 1. auth decorator を既に付けている endpoint

`mine-py` 側で `@require_auth()` / `@require_role(...)` を既に付けている endpoint がある場合、今回の fast-domain 更新後は本当に保護されます。

確認項目:

- 想定どおり未認証で `401` になるか
- 想定どおり権限不足で `403` になるか
- これまで通っていたテストが、実は no-op 前提で書かれていないか

### 2. `current_user` を受け取る endpoint

auth decorator と組み合わせた endpoint で `current_user` 引数を受け取っている場合、decorator 経由でユーザー情報が注入されます。

確認項目:

- `current_user` の受け取り前提が endpoint 実装と一致しているか
- `Depends(get_current_active_user)` の直書きと decorator の二重指定になっていないか

### 3. Bearer / Cookie を切り替える test / config

`enable_bearer` / `enable_cookie` を test や app 設定で切り替えている場合、今回の変更でその config が app/test 構築時に反映されるようになりました。

確認項目:

- test fixture で auth config を切り替えている箇所が期待どおりに動くか
- Cookie 認証前提の browser / frontend 連携がある場合、`/auth/me` などの保護 endpoint に cookie でアクセスできるか

## 変更不要なケース

次のような場合は、特にコード変更が不要な可能性が高いです。

- `mine-py` 側で auth decorator をまだ使っていない
- 認証は `Depends(get_current_active_user)` を直接書いている
- backend 切替を runtime や test で動的に変えていない

ただし、この場合でも fast-domain の更新後に auth 関連のテストを一度流すことは推奨します。

## 推奨する確認手順

1. `mine-py` 側で `require_auth` / `require_role` の使用箇所を検索する
2. 該当 endpoint の `401` / `403` 挙動を API test で確認する
3. `current_user` を引数で受ける endpoint があれば、注入前提の挙動を確認する
4. Cookie 認証を使う画面や API があれば、login 後の保護 endpoint を確認する

## 参考

- `docs/guides/auth/README.md`
- `docs/guides/auth/implementation_check.md`
- `docs/issue/completed/042_auth_documentation_alignment_and_refactor_scope.md`

Last updated: 2026-03-28
