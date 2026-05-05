# Issue: auth access token のクライアント検証契約と JWKS 対応

## ステータス
- **作成日**: 2026-05-06
- **優先度**: 高
- **複雑度**: 高

## 問題説明
fast-domain の auth は FastAPI Users の `JWTStrategy` により JWT access token を発行しているが、client / BFF / SSR middleware が安定してローカル検証するための契約が未整備である。

現状では issuer / audience を project ごとに明示設定できず、`iat` や UI 最適化用 claim の方針も docs に明記されていない。また、HS256 の共有秘密鍵を client runtime に配布せずに検証するための RS256 / JWKS の標準導線がない。

## 期待される動作
- 既存の HS256 + `auth.secret_key` 利用を壊さず維持する
- access token の issuer / audience / iat / role claim を設定で制御できる
- RS256 利用時は private key で署名し、public key で fast-domain 内部検証できる
- RS256 利用時に公開鍵だけを返す JWKS endpoint を提供できる
- token のローカル検証で revoke / DB 上の role 変更までは検出できないことを docs に明記する

## 実装計画
1. `AuthConfig` に JWT claim / RS256 / JWKS 用の設定を追加する
2. FastAPI Users の `JWTStrategy` 互換の薄い custom strategy を追加し、追加 claim と `kid` header を扱う
3. `get_jwt_strategy()` を新設定に対応させ、production safety check を拡張する
4. auth router に設定可能な JWKS endpoint を追加する
5. auth guide / implementation check に token 契約と運用注意を追記する
6. unit / integration tests で HS256 互換、claim、RS256、JWKS、invalid token を確認する

## 完了基準
- HS256 の既存 login / `/auth/me` / Cookie 認証テストが通る
- issuer / audience / iat / role claim を含む token を発行できる
- RS256 token を public key で検証でき、fast-domain の current user dependency でも認証できる
- `GET /.well-known/jwks.json` が private key / secret を含まず公開鍵 JWK だけを返す
- production で RS256 設定不足が fail fast する
- docs に client-side validation の範囲と限界が明記される

## 関連ドキュメント
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/docs/proposals/032_fast_domain_auth_jwt_verification_contract.md`
- `docs/guides/auth/README.md`
- `docs/guides/auth/implementation_check.md`
- `docs/guides/testing/README.md`

## 結果
- **結果**: Accepted / Completed
- **理由**: 現行 auth はすでに JWT access token を発行しており、本件は token 形式の破壊的変更ではなく、既存の HS256 Bearer/Cookie 認証を維持したまま client-side validation 用の claim 契約、RS256、公開鍵配布を追加する内容だったため。
- **検証**:
  - `poetry run pytest tests/unit_tests/test_auth_config.py tests/unit_tests/test_auth_jwt.py tests/unit_tests/test_auth_models.py tests/unit_tests/test_auth_schemas.py tests/unit_tests/test_auth_decorators.py tests/integration_tests/test_auth_integration.py tests/integration_tests/test_cookie_auth.py tests/integration_tests/test_optional_auth.py tests/integration_tests/test_auth_client_factory_async.py -q`
  - `poetry run pytest tests/unit_tests/test_config.py tests/unit_tests/test_routes.py --no-cov -q`
  - `poetry run pytest tests/integration_tests/test_app.py -q`
