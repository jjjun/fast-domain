# Proposal #010: mine-py で fast-domain auth JWT 検証契約を適用する

## Metadata

| Item | Value |
|------|---|
| ID | 010 |
| Target package | `mine-py` |
| Type | `migration / contract` |
| Status | `proposed` |
| Created | 2026-05-06 |
| Updated | 2026-05-06 |

---

## Summary

fast-domain 側で、auth access token のクライアント検証契約を整備した。
これにより、mine-dashboard / SSR / middleware は `exp` / `iss` / `aud` /
署名を upstream API へ問い合わせずに検証できる。

mine-py 側では、fast-domain の新しい auth 設定を `config_hook.py` から
反映し、環境ごとの鍵配置と dashboard への共有方法を整える必要がある。
この proposal は、mine-py 側で行うべき追従作業を共有するための文書である。

---

## Background

- mine-dashboard では期限切れまたは無効な Cookie を持つ状態で保護ページへ直接アクセスすると、SSR / middleware で token を安定してローカル検証できず、保護ページの flash 遷移が起きていた。
- mine-api の auth 実装は mine-py 固有ではなく fast-domain の `fast_domain.auth` をそのまま利用している。
- そのため、JWT 契約、issuer / audience、RS256、JWKS は fast-domain 側の auth 機能として整備した。
- fast-domain 側の実装は完了しているため、残作業は mine-py 側の設定反映と運用ルール整理である。

---

## Current state and problem

### Current state

fast-domain 側では次の機能が利用可能になった。

- `config.auth.access_token_issuer`
- `config.auth.access_token_audience`
- `config.auth.access_token_include_iat`
- `config.auth.access_token_include_role`
- `config.auth.algorithm = "HS256" | "RS256"`
- `config.auth.private_key`
- `config.auth.public_key`
- `config.auth.key_id`
- `config.auth.jwks_enabled`
- `config.auth.jwks_path`
- `config.auth.jwks_cache_control`
- RS256 利用時の `GET /.well-known/jwks.json`

HS256 は後方互換として維持されている。RS256 を使う場合、access token は
private key で署名され、fast-domain 内部の認証処理は public key で検証する。
JWKS endpoint は public key 由来の JWK だけを返し、private key や HS256 secret
は返さない。

### Problem

mine-py 側で issuer / audience / algorithm / key 設定を反映しない限り、
dashboard 側は project 固有の token 契約として安全に検証できない。

また、RS256 を使う場合は、mine-api runtime、dashboard runtime、vault / env の
どこに private key / public key / JWKS URL を配置するかを明確にする必要がある。

---

## Proposed change

### Proposal

mine-py 側で次を行う。

1. `src/mine_py/config_hook.py` で fast-domain auth の JWT 契約設定を反映する。
2. production では RS256 を推奨し、private key は mine-api のみが読む。
3. dashboard 側には JWKS URL または public key を共有する。
4. issuer / audience は環境ごとに明示設定する。
5. local / dev で HS256 を維持する場合でも、共有 secret の配布範囲を docs に明記する。
6. `/auth/login` の token payload と `/.well-known/jwks.json` を runtime 確認対象に追加する。

設定例:

```python
def hook_config(config):
    config.auth.enable = True
    config.auth.algorithm = "RS256"
    config.auth.private_key = os.environ["MINE_API_AUTH_PRIVATE_KEY"]
    config.auth.public_key = os.environ["MINE_API_AUTH_PUBLIC_KEY"]
    config.auth.key_id = os.environ.get("MINE_API_AUTH_KEY_ID", "mine-api-2026-05")
    config.auth.access_token_issuer = "mine-api"
    config.auth.access_token_audience = "mine-dashboard"
    config.auth.access_token_include_iat = True
    config.auth.access_token_include_role = False
    return config
```

`access_token_include_role=True` は UI の早期分岐には便利だが、role 変更後も token
期限までは古い値が残る。mine-py / mine-dashboard 側で使う場合も、認可の正本は
引き続き `/auth/me` と DB 上の `User.role` として扱う。

### Non-goals

- mine-py 側で独自の auth 実装を追加しない。
- fast-domain の JWTStrategy を mine-py で fork しない。
- local JWT validation だけで logout / revoke / inactive user / role change を検出しようとしない。

---

## Impact

### Impact on target package

mine-py 側で必要な変更:

- `src/mine_py/config_hook.py` に fast-domain auth JWT 設定を追加する
- vault / env の key 名と配置ルールを決める
- mine-dashboard へ JWKS URL または public key を共有する
- production / dev の auth token 検証手順を docs に追記する
- runtime check で login token と JWKS endpoint を確認する

### Impact on fast-domain

fast-domain 側の対応は完了済み。

- JWT claim 契約を設定可能にした
- HS256 互換を維持した
- RS256 署名と public key 検証を追加した
- JWKS endpoint を追加した
- auth guide / implementation check / tests を更新した

---

## Migration or rollout notes

推奨 rollout:

1. mine-py dev / staging で issuer / audience を設定し、HS256 のまま token payload を確認する。
2. RS256 key pair を vault / env に配置し、mine-api で token 発行と `/auth/me` を確認する。
3. `/.well-known/jwks.json` が `kid` / `alg` / `n` / `e` を返し、private material を含まないことを確認する。
4. mine-dashboard middleware / SSR を JWKS または public key 検証へ切り替える。
5. production では key rotation 手順と cache-control の扱いを運用 docs に残す。

Local validation の限界:

- 期限切れ、issuer mismatch、audience mismatch、署名不一致は検出できる。
- logout、revocation、inactive user、deleted user、role change は検出できない。
- current user / profile / server-side auth state が必要な場合は `/auth/me` を使う。

---

## Related files

- `fast-domain/src/fast_domain/auth/config.py`
- `fast-domain/src/fast_domain/auth/backend.py`
- `fast-domain/src/fast_domain/auth/jwt.py`
- `fast-domain/src/fast_domain/auth/api/routes.py`
- `fast-domain/docs/guides/auth/README.md`
- `fast-domain/docs/guides/auth/implementation_check.md`
- `fast-domain/docs/issues/completed/116_auth_jwt_verification_contract_and_jwks.md`
- `mine-py/src/mine_py/config_hook.py`
- `mine-py/docs/proposals/032_fast_domain_auth_jwt_verification_contract.md`
- `mine-js-monorepo/docs/issues/active/219_mine_dashboard_session_validation_in_middleware.md`

---

## Discussion log

### 2026-05-06

- mine-py からの proposal #032 を受け、fast-domain 側で auth JWT 検証契約を実装した。
- fast-domain 側では HS256 互換、issuer / audience / iat / optional role claim、RS256、JWKS endpoint、docs、tests まで完了。
- 次のアクションは mine-py 側での config_hook 反映と、dashboard への JWKS / public key 共有。

---

## Decision

- Decision: Proposed
- Date: 2026-05-06
- Related issue: `docs/issues/completed/116_auth_jwt_verification_contract_and_jwks.md`
