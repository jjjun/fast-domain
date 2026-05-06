# Issue: auth JWT 運用タスクの追加

## ステータス
- **作成日**: 2026-05-06
- **完了日**: 2026-05-06
- **優先度**: 中
- **複雑度**: 中

## 問題説明
fast-domain は auth access token の issuer / audience / RS256 / JWKS 契約を扱えるようになったが、実効設定の確認、設定不整合の診断、RS256 鍵ペア生成を安全に行う標準タスクがない。

downstream project では手動の Python snippet や openssl に依存して JWT 設定を確認する必要があり、API 側が HS256 のまま dashboard 側だけが RS256 / JWKS 検証へ進むと、ログイン後の middleware 検証で失敗しやすい。

## 期待される動作
fast-domain の `auth` feature に、汎用的な JWT 運用タスクを追加する。

- `auth.status`
  - auth JWT の実効設定を安全な形で表示する
  - `private_key` / `secret_key` の本文は表示しない
  - key の有無、algorithm、issuer、audience、JWKS 設定、cookie / registration の安全設定を確認できる
- `auth.doctor`
  - RS256 設定不足、JWKS 無効、`key_id` 未設定、production の危険設定などを診断する
  - downstream 固有の issuer / audience は固定せず、引数で期待値を受け取る
  - online JWKS 確認は `--base-url` が渡された場合だけ行う
- `auth.generate-rs256-keypair`
  - Python `cryptography` で RS256 用 key pair を生成する
  - default の生成先は `config.data_path / "secrets" / "auth"` とする
  - `uploads` 配下には配置しない
  - 既存ファイルは `--force` なしで上書きしない
  - private key / secret は stdout、例外、debug log に出さない

## 対応結果
- `src/fast_domain/auth/ops.py` を追加し、status / doctor / RS256 key generation の実処理を分離した。
- `src/fast_domain/auth/tasks/auth.py` に `auth.status`、`auth.doctor`、`auth.generate-rs256-keypair` を追加した。
- 引数なしの `auth.generate-rs256-keypair` で project / exec_env / month ベースの `key_id` を自動選択し、貼り付け用の `hook_config` snippet を出力するようにした。
- `auth.status` に新規連携向けの推奨 algorithm、推奨 key directory / key_id を表示し、`auth.doctor` に鍵生成 hint を追加した。
- `auth.generate-rs256-keypair` の `hook_config` snippet に issuer / audience 設定を追加し、`--issuer` / `--audience` で上書きできるようにした。
- `auth.status` に推奨 issuer / audience を追加した。
- HS256 は後方互換・単純構成向けとして維持しつつ、外部 runtime / BFF / gateway / 他 service が token を検証する構成では RS256 + JWKS 推奨として診断・資料を調整した。
- `fast_domain.cli.formatting` を追加し、`auth.doctor` の診断レベルを interactive terminal では色付き、`--color` / `FORCE_COLOR=1` / `CLICOLOR_FORCE=1` では強制色付き、`--no-color` / `NO_COLOR` では plain text で表示するようにした。
- `tests/unit_tests/test_auth_ops.py` と `tests/unit_tests/tasks/test_auth_tasks.py` で secret 非表示、既存 key file 保護、JWK private material 検出、diagnostic 判定、task wrapper を検証した。
- `docs/guides/auth/README.md` と `docs/guides/auth/implementation_check.md` に運用手順と制約を追記した。

## 実装判断
- fast-domain 側では mine-py 固有値を固定せず、expected issuer / audience は `auth.doctor` の任意引数で受ける。
- key path 設定は今回追加せず、生成した PEM を downstream project の `config_hook.py` や vault integration で読み込む運用にする。
- 起動時や config load 時の鍵自動生成は行わない。

## 検証
- `poetry run pytest tests/unit_tests/test_auth_ops.py tests/unit_tests/tasks/test_auth_tasks.py tests/unit_tests/test_auth_config.py tests/unit_tests/test_auth_jwt.py tests/integration_tests/test_auth_integration.py tests/integration_tests/test_cookie_auth.py tests/integration_tests/test_optional_auth.py -q`
- `poetry run pytest tests/unit_tests/invoke/test_loader.py -q`
- `poetry run pytest tests/unit_tests/test_auth_ops.py tests/unit_tests/tasks/test_auth_tasks.py tests/unit_tests/invoke/test_loader.py -q`
- `poetry run invoke --list`

## 完了基準
- `poetry run invoke --list` で `auth.status`、`auth.doctor`、`auth.generate-rs256-keypair` が確認できる。
- `auth.status` が secret / private key 本文を出さずに実効設定を表示する。
- `auth.doctor` が RS256 / JWKS / production safety の代表的な不整合を `ok` / `warn` / `fail` で返す。
- `auth.generate-rs256-keypair` が `config.data_path/secrets/auth` 配下に private/public PEM を生成する。
- 既存 key file は `--force` なしで上書きされない。
- 起動時や config load 時に鍵を自動生成しない。
- mine-py 固有の issuer / audience / env 名を fast-domain 本体に固定しない。
- auth guide に鍵配置、stdout 禁止、rotation 時の注意が明記される。

## 関連ドキュメント
- `C:/Users/jj/Desktop/workspace_main/projects/mine-js-monorepo/docs/proposals/005_mine_py_auth_jwt_ops_tasks.md`
- `docs/guides/auth/README.md`
- `docs/guides/auth/implementation_check.md`
- `docs/guides/invoke/README.md`
- `docs/issues/completed/116_auth_jwt_verification_contract_and_jwks.md`
