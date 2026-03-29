# Issue: auth テスト標準化と consumer project 向け guide 整理

## ステータス
- **作成日**: 2026-03-28
- **優先度**: 高
- **複雑度**: 中

## 背景
`mine-py` で `fast-domain` の auth を導入した結果、admin 限定 API の route test をどう標準化するかが課題になった。

`fast-domain` には既に以下の helper / fixture がある。

- `create_auth_test_client()`
- `auth_client_factory`
- `auth_api_client`
- `create_test_user_with_role(...)`
- `authenticated_request(...)`

一方で、consumer project がそのまま使える標準パターンは guide 上で十分に整理されていなかった。
特に次の点が不足していた。

- admin 限定 endpoint に対する `401` / `403` / 成功系の標準パターン
- Bearer only / Cookie only / Bearer + Cookie の切替例
- plain `client` ベースの route test を auth 前提へ移行する最小例
- multipart upload や file download を含む auth test の実例

`mine-py` 側の提案書:
[`fast_domain_auth_test_helper_proposal_2026-03-28.md`](C:\Users\jj\Desktop\workspace_main\projects\mine-py\docs\guides\tmp\fast_domain_auth_test_helper_proposal_2026-03-28.md)

## 対象 endpoint
consumer project 向けの標準実例として、次の endpoint 群を auth 対象にする。

- Info エンドポイント群
- assets エンドポイント群
- Tasks エンドポイント群
- `POST /files/upload`
- `GET /files/{path}`

今回の方針では、上記 endpoint はすべて **admin 限定** とする。

## 期待される動作
- 未認証リクエストは `401`
- 認証済み一般 user は `403`
- 認証済み admin は成功ステータスを返す
- 既存 helper と fixture を使って consumer project が同じパターンを再利用できる
- guide と integration test が同じ期待値を示している

## 実装計画
1. Info / assets / Tasks / files router に admin 認可を適用する
2. 既存 integration test を auth 前提に移行し、admin context を与えて既存挙動を維持する
3. auth 専用 integration test を追加し、未認証 / user / admin の 3 パターンを固定する
4. multipart upload と file download を含む auth test 例を追加する
5. auth guide / testing guide / feature guide を現行方針に合わせて更新する
6. consumer project 向けに、そのまま移植しやすい移行メモを `docs/guides/tmp/` に追加する

## 進捗メモ
- [x] Info / assets / Tasks / files に admin 認可を適用
- [x] 既存 integration test を admin context 前提へ調整
- [x] auth 専用 integration test を追加
- [x] auth / testing / feature guide を更新
- [x] consumer project 向け移行メモを追加
- [x] 関連 integration test を実行して通過を確認

## 実装メモ
- Info, assets, Tasks は router-level dependency で admin 認可を掛ける
- files は upload と serve の両方を admin 限定にする
- auth 専用 test では `create_test_user_with_role(...)` と `authenticated_request(...)` を標準例として使う
- 既存の feature test は auth 挙動ではなく feature 挙動に集中させるため、fixture 側で admin user override を与える

## 完了基準
- 対象 endpoint の auth 方針が実装と docs で一致している
- 対象 endpoint に対する `401` / `403` / admin 成功系が integration test で固定されている
- multipart upload と file download の auth test 例が存在する
- Bearer / Cookie 切替パターンが guide に記載されている
- consumer project が plain `client` ベースの route test を auth 前提へ移行できる資料がある

## 関連ドキュメント
- [Authentication Guide](../../guides/auth/README.md)
- [Testing Guide](../../guides/testing/README.md)
- [Info Guide](../../guides/info/README.md)
- [Assets Guide](../../guides/assets/README.md)
- [Invoke Guide](../../guides/invoke/api.md)
- [Files Guide](../../guides/files/README.md)
- [consumer 向け移行メモ](../../guides/tmp/consumer_admin_auth_test_migration_2026-03-28.md)
