# Issue: auth login rate limit contract

## ステータス

- **作成日**: 2026-05-07
- **優先度**: 高
- **複雑度**: 高

## 問題説明

`POST /auth/login` は現在、失敗時に `400 LOGIN_BAD_CREDENTIALS` を返すだけで、
credential brute-force を抑制する rate limit contract を持たない。

mine-dashboard 側から、production の login rate limit は dashboard ではなく
mine-api が所有すべきという提案が来ている。mine-api は fast-domain の auth
feature を利用しているため、実装責務は fast-domain の `fast_domain.auth`
に置くのが自然である。

client / dashboard 側だけで rate limit を実装すると、以下の問題が残る。

- dashboard を経由しない client が `/auth/login` を直接叩ける
- dashboard instance の再起動や水平分散で counter が分散する
- `429` / `Retry-After` / error body の契約が client ごとにずれる
- credential validation を受ける upstream API 側に audit log が集約されない

## 期待される動作

`fast_domain.auth` の `/auth/login` が、設定に応じて login rate limit を行う。

- block 判定は password verification 前に実行する
- failed credential attempt を主に count する
- email / client IP / email+IP の複数 key を扱える
- blocked request は HTTP `429` を返す
- `Retry-After` header と JSON body の `retry_after` を返す
- error body は email 存在有無を漏らさない
- production では shared store を使える設計にする
- memory store は local/dev fallback として明示的に扱う
- audit log には password / token / secret を出さない

## 実装計画

1. `AuthConfig` に login rate limit 設定を追加する
2. auth rate limit service / store abstraction を追加する
3. memory store を実装する
4. Redis store を runtime optional import で実装する
5. `/auth/login` に pre-check / post-record を組み込む
6. `429` response schema と `Retry-After` header を追加する
7. unit / integration test を追加する
8. auth guide / implementation check を更新する

## 完了基準

- `/auth/login` が設定された失敗回数を超えると `429` を返す
- `Retry-After` header と `retry_after` body が一致する
- success は failure counter を email+IP 単位で clear する
- broad IP counter は success で clear しない
- missing / malformed request は credential failure counter と分けて扱える
- production shared store 設定の運用方針が docs に記載される
- 関連 auth tests が通る

## 関連ドキュメント

- `docs/guides/auth/README.md`
- `docs/guides/auth/implementation_check.md`
- `docs/guides/testing/README.md`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-js-monorepo/docs/proposals/007_mine_api_login_rate_limit.md`

## Completion Notes

- Completed on: 2026-05-07
- Added opt-in login rate limit settings to `AuthConfig`.
- Added memory and Redis-backed fixed-window login failure counters.
- `POST /auth/login` now performs a pre-password-verification block check when enabled.
- Failed credential attempts increment configured counters.
- Blocked requests return HTTP `429` with `Retry-After` and JSON `retry_after`.
- Successful login clears the email+IP counter only.
- Added unit and integration coverage for the contract.
- Updated auth guide, client guide, and implementation check.
