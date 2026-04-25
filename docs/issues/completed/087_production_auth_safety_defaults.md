# Issue 087: 本番向け認証設定の安全側 fail とデフォルト値整理

## ステータス

- **作成日**: 2026-04-25
- **完了日**: 2026-04-25
- **優先度**: 高
- **複雑度**: 中

## 実装結果

- `AuthConfig.validate_production_safety(exec_env=...)` を追加し、本番環境で unsafe な auth 設定を起動前に拒否するようにした
- `config.exec_env` が `prod` / `production` の場合、以下を強制するようにした
  - `config.auth.secret_key` が設定されていること
  - Cookie auth 有効時は `config.auth.cookie_secure=True`
  - public registration を使う場合は `config.auth.allow_user_registration_in_production=True` による明示 opt-in
- JWT strategy / auth backend / user manager が同じ production validation を使うようにした
- `auth.create-admin` / `create_admin_user()` が production で `admin123` を拒否するようにした
- Auth guide と default admin creation guide に production baseline を追記した

## 検証

- `poetry run pytest tests/unit_tests/test_auth_config.py tests/integration_tests/test_create_admin_command.py tests/unit_tests/tasks/test_auth_tasks.py -q`
- `poetry run pytest tests/integration_tests/test_auth_integration.py tests/integration_tests/test_cookie_auth.py tests/integration_tests/test_auth_decorator_crud_integration.py tests/integration_tests/test_optional_auth.py -q`
- `git diff --check`

## 問題説明

`fast-domain` は本番利用される consumer package から認証基盤として使われるが、現状のデフォルト設定は本番誤設定を警告に留めている。

確認した実装:

- `src/fast_domain/auth/config.py:31` の `secret_key` は `None` が既定
- `src/fast_domain/auth/backend.py:57` / `src/fast_domain/auth/manager.py:129` で `CHANGE_THIS_SECRET_KEY` にフォールバックする
- `src/fast_domain/auth/backend.py:67` は warning のみで起動を止めない
- `src/fast_domain/auth/config.py:42` の `cookie_secure` は `False` が既定
- `src/fast_domain/auth/config.py:50` の `allow_user_registration` は `True` が既定
- `src/fast_domain/auth/config.py:54` の `default_admin_password` は `admin123`

`docs/guides/auth/README.md` は Bearer / Cookie 両対応や public register の仕様を示しているが、本番環境で必須にすべき secret / cookie / registration / 初期 admin password の安全確認は実装側で強制されていない。

## 影響

- JWT 署名 secret の未設定に気づかないまま本番投入すると、既知 secret によるトークン偽造リスクがある
- HTTPS 運用でも `cookie_secure=False` のまま Cookie 認証を有効化できる
- public registration が想定外に開いたままになる可能性がある
- `create-admin` 系の運用で既定パスワードが残ると初期侵入リスクになる

## 期待される動作

本番判定時は、危険な認証デフォルトを warning ではなく明示的な起動失敗または runtime check failure として扱う。

最低限:

- `config.auth.enable=True` かつ本番環境では `config.auth.secret_key` を必須にする
- Cookie auth 有効時は、本番環境で `cookie_secure=True` を必須または強く検証する
- public registration の既定を本番で明示 opt-in にする
- `default_admin_password` が既定値のままなら `create-admin` 実行を拒否する

## 実装計画

1. 本番判定に使う設定名を guide に明記する
2. auth 設定 validation を追加し、起動時または auth backend 構築時に検証する
3. `create-admin` タスク / スクリプトでも既定 password を拒否する
4. `docs/guides/auth/README.md` と client / default user creation guide を更新する
5. 本番判定時の unit test / integration test を追加する

## 完了基準

- 本番設定で `secret_key` 未設定のまま auth を有効化すると失敗する
- 本番 Cookie auth で `cookie_secure=False` のままなら失敗または明示的な bypass 設定が必要になる
- 既定 admin password で初期 admin を作成できない
- public registration の本番推奨設定が guide と実装で一致している

## 関連ドキュメント

- [Auth Guide](../../guides/auth/README.md)
- [Default User Creation](../../guides/auth/default_user_creation.md)
- [Testing Guide](../../guides/testing/README.md)
