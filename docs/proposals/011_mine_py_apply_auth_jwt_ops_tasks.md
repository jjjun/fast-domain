# Proposal #011: mine-py で fast-domain auth JWT ops task を取り込む

## Metadata

| Item | Value |
|------|---|
| ID | 011 |
| Target package | `mine-py` |
| Type | `migration / guide / operations` |
| Status | `proposed` |
| Created | 2026-05-06 |
| Updated | 2026-05-06 |

---

## Summary

fast-domain に auth JWT の状態確認、診断、RS256 鍵ペア生成を行う標準 task を追加した。
mine-py 側では、この task 群を利用して JWT 設定を確認し、RS256/JWKS 前提の
`config_hook.py` 設定を取り込むことを提案する。

この提案は、mine-api / dashboard / mobile backend など複数 runtime が token を扱う
構成で、HS256 の共有 secret 依存を減らし、公開鍵で検証できる運用へ寄せるための
project-side 作業を整理する。

---

## Background

- mine-py は fast-domain の auth feature を利用している。
- dashboard / SSR middleware / mobile app backend / API key 発行など、token を扱う
  runtime が増えると、共有 secret を各 runtime に配布する HS256 よりも、
  API 側だけが private key を持ち、検証側は JWKS / public key を使う RS256 の方が扱いやすい。
- fast-domain 側では `auth.status`、`auth.doctor`、`auth.generate-rs256-keypair`
  を追加し、利用者が JWT 設定状態と推奨設定を確認できるようにした。
- `auth.generate-rs256-keypair` は secret / private key 本文を stdout に出さず、
  `config_hook.py` に貼り付けるための path-based helper を表示する。

---

## Current state and problem

### Current state

fast-domain で利用できる task:

- `poetry run invoke auth.status`
  - 実効 auth 設定を secret material なしで表示する。
  - 推奨 key directory、`key_id`、issuer、audience も表示する。
- `poetry run invoke auth.doctor`
  - algorithm、key material、JWKS、issuer、audience、production safety を診断する。
  - TTY 自動判定 / `FORCE_COLOR=1` / `CLICOLOR_FORCE=1` / `--no-color` に対応する。
- `poetry run invoke auth.generate-rs256-keypair`
  - `<config.data_path>/secrets/auth` 配下に RS256 private/public PEM を生成する。
  - 既存の完全な鍵ペアがある場合は上書きせず、設定 helper を再表示する。
  - `--force` で明示上書き、`--key-id` で別鍵生成、`--issuer` / `--audience` で
    出力 snippet の claim 設定を変更できる。

### Problem

mine-py 側でこの運用を取り込まない場合、以下が利用者判断に残る。

- RS256 鍵をどこに生成し、どの `config_hook.py` 設定で読むか。
- issuer / audience を mine-py の runtime 名にどう合わせるか。
- 鍵ファイルを Git 管理しないことをどこで明示するか。
- 既存鍵がある場合に、再生成ではなく既存鍵設定を再利用する判断をどう案内するか。
- dashboard / mobile backend / API key issuer など token 検証側へ、JWKS URL と
  issuer / audience をどう共有するか。

---

## Proposed change

### Proposal

mine-py 側で次を行う。

1. fast-domain の auth JWT ops task が含まれる版へ依存を更新する。
2. mine-py の `config_hook.py` に、`auth.generate-rs256-keypair` が出力する
   helper 形式で RS256 設定を追加する。
3. 鍵ファイルは `data/.../secrets/auth` 配下に置き、Git 管理しない。
4. mine-py の issuer / audience を明示する。
   - 例: `mine-api`
   - 例: `mine-dashboard`
5. `auth.status` / `auth.doctor` を dev / staging / production の確認手順に入れる。
6. dashboard / mobile backend など検証側へ、JWKS URL と issuer / audience を共有する。

推奨コマンド例:

```bash
poetry run invoke auth.generate-rs256-keypair \
  --issuer mine-api \
  --audience mine-dashboard
```

出力される helper の取り込み例:

```:config_hook.py
def apply_auth_rs256_config(config):
    key_id = "mine_py-dev-rs256-2026-05"
    key_dir = Path(config.data_path) / "secrets" / "auth"
    private_key_path = key_dir / f"{key_id}-private.pem"
    public_key_path = key_dir / f"{key_id}-public.pem"

    if not private_key_path.exists() or not public_key_path.exists():
        return

    config.auth.enable = True
    config.auth.algorithm = "RS256"
    config.auth.private_key = private_key_path.read_text(encoding="utf-8")
    config.auth.public_key = public_key_path.read_text(encoding="utf-8")
    config.auth.key_id = key_id
    config.auth.access_token_issuer = "mine-api"
    config.auth.access_token_audience = "mine-dashboard"
    config.auth.jwks_enabled = True

def hook_config(config):
    ...
    if config.package_name == "mine_py":
        apply_auth_rs256_config(config)
    return config
```

### Non-goals

- fast-domain 側に mine-py 固有の issuer / audience を固定しない。
- 今回は multi-key JWKS / zero-downtime key rotation までは扱わない。
- mine-py 側に独自 auth implementation を追加しない。
- private key を Git、proposal、issue、ログ、CI output に貼り付けない。

---

## Impact

### Impact on target package

mine-py 側で必要になる変更:

- `src/mine_py/config_hook.py` に RS256 helper を追加する。
- `data/.../secrets/auth/*-private.pem` と `*-public.pem` の配置、バックアップ、
  配布方法を決める。
- `.gitignore` または既存 ignore で `data/**/secrets/` が除外されていることを確認する。
- dashboard / mobile backend / API key consumer に以下を共有する。
  - `issuer`
  - `audience`
  - JWKS URL: `/.well-known/jwks.json`
  - `kid`
- `auth.doctor` を deployment check に入れる。

### Impact on fast-domain

fast-domain 側の実装は完了済み。

- `auth.status`
- `auth.doctor`
- `auth.generate-rs256-keypair`
- RS256/JWKS 推奨 guide
- config helper 出力
- secret material を stdout に出さないテスト

---

## Migration or rollout notes

推奨 rollout:

1. mine-py の dev 環境で fast-domain 依存を更新する。
2. `poetry run invoke auth.status` で現状を確認する。
3. `poetry run invoke auth.generate-rs256-keypair --issuer mine-api --audience mine-dashboard`
   を実行する。
4. 出力された `config_hook.py` helper を mine-py の hook に反映する。
5. `poetry run invoke auth.doctor --expected-issuer mine-api --expected-audience mine-dashboard`
   を実行する。
6. `/.well-known/jwks.json` が public key material のみを返すことを確認する。
7. dashboard / mobile backend 側の JWT 検証設定を issuer / audience / JWKS URL に合わせる。

注意:

- `--force` は既存鍵を上書きするため、発行済み token が検証不能になる可能性がある。
- 既に完全な鍵ペアがある場合、`auth.generate-rs256-keypair` は上書きせず helper を再表示する。
- production で zero-downtime key rotation が必要な場合は、multi-key JWKS を別 issue として扱う。

---

## Related files

- `fast-domain/src/fast_domain/auth/ops.py`
- `fast-domain/src/fast_domain/auth/tasks/auth.py`
- `fast-domain/src/fast_domain/cli/formatting.py`
- `fast-domain/docs/guides/auth/README.md`
- `fast-domain/docs/guides/auth/implementation_check.md`
- `fast-domain/docs/issues/completed/117_auth_jwt_ops_tasks.md`
- `mine-py/src/mine_py/config_hook.py`
- `mine-py/docs/proposals/032_fast_domain_auth_jwt_verification_contract.md`
- `mine-js-monorepo/docs/proposals/005_mine_py_auth_jwt_ops_tasks.md`

---

## Discussion log

### 2026-05-06

- fast-domain 側で JWT ops task を追加し、RS256/JWKS 推奨の運用に寄せた。
- `auth.generate-rs256-keypair` は引数なしで推奨 key_id / issuer / audience を出し、
  `config_hook.py` 向け helper を表示する形にした。
- 既存鍵がある場合は traceback ではなく、上書きせず helper を再表示する挙動にした。
- mine-py 側では、この helper を取り込んで issuer / audience を mine-py runtime 名へ
  合わせる必要がある。

---

## Decision

- Decision: Proposed
- Date: 2026-05-06
- Related issue: `docs/issues/completed/117_auth_jwt_ops_tasks.md`
