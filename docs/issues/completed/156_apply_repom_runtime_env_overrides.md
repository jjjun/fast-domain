# Issue: repom runtime env override helpers を fast-domain config_hook に適用する

## ステータス

- **作成日**: 2026-05-22
- **完了日**: 2026-05-22
- **優先度**: 中
- **複雑度**: 低

## 問題説明

repom が `repom.config_hooks/` に database / PostgreSQL / pgAdmin / Redis / SQLite
向けの runtime env override helper を追加した。fast-domain の repom 向け default は
`fast_domain.config_hook:hook_config` にあるため、fast-domain 側で helper を呼ばないと
`.env` や CI/CD の環境変数が fast-domain の hard-coded default を上書きできない。

現状は `apply_redis_env_overrides(config)` のみ呼ばれており、`REPOM_DATABASE_URL`,
`DB_TYPE`, `POSTGRES_PORT`, `PGADMIN_DEFAULT_EMAIL`, `SQLITE_DB_PATH` などは同じ流れで
適用されない。

## 期待される動作

fast-domain の project default を先に設定し、その後に repom runtime env override helper
を適用する。明示された環境変数は fast-domain の default より優先される。

## 実装計画

1. `src/fast_domain/config_hook.py` に repom の database / postgres / pgAdmin / SQLite helper を追加する
2. 既存 Redis helper と合わせて、project default 後にまとめて適用する
3. `tests/unit_tests/test_config_hook_standalone.py` に override の単体テストを追加する
4. `docs/guides/config_hook.md` の runtime override 説明を Redis 限定から repom 全体へ更新する
5. 必要なら `.env.example` を追加する

## 完了基準

- [x] fast-domain default 後に repom runtime env override helper が呼ばれる
- [x] database / PostgreSQL / pgAdmin / Redis / SQLite の主要 env override が単体テストで確認される
- [x] config hook guide が現行の helper と環境変数一覧に合っている
- [x] `uv run pytest tests/unit_tests/test_config_hook_standalone.py -q` が成功する

## 完了メモ

- `fast_domain.config_hook:hook_config` で repom config 向けに database / PostgreSQL / pgAdmin / Redis / SQLite の runtime env override helper を適用するようにした
- `.env.example` を追加し、fast-domain / repom の runtime env override 例を整理した
- `docs/guides/config_hook.md` の runtime override 説明を Redis 限定から repom runtime override 全体へ更新した
- 検証:
  - `uv run pytest tests/unit_tests/test_config_hook_standalone.py -q`
  - `uv run ruff check src/fast_domain/config_hook.py tests/unit_tests/test_config_hook_standalone.py`

## 関連ドキュメント

- `docs/guides/config_hook.md`
- `docs/guides/testing/README.md`
- `C:/Users/jj/Desktop/workspace_main/projects/repom/docs/proposals/003_fast_domain_apply_runtime_env_overrides.md`
