# Issue: Docker auto-start runtime env override を追加する

## ステータス

- **作成日**: 2026-05-23
- **完了日**: 2026-05-23
- **優先度**: 中
- **複雑度**: 低

## 問題説明

repom の runtime env override により DB / Redis 接続値を外部サービスへ向けられるようになったが、
Docker auto-start の制御は fast-domain 側の lifecycle policy として残っている。

そのため、外部 PostgreSQL / Redis を使う環境では、fast-domain 側の
`postgres_docker_auto_start` / `redis_docker_auto_start` を明示的に無効化する入口が必要になる。

## 期待される動作

fast-domain の Docker auto-start policy を環境変数で明示的に上書きできる。
自動的な external host 判定は今回の対象外とし、明示 env のみを採用する。

## 実装計画

1. `src/fast_domain/config_hooks/docker_autostart.py` を追加する
2. `apply_docker_autostart_env_overrides(config)` を `FastDomainConfig` 専用 helper として実装する
3. `fast_domain.config_hook:hook_config` の fast-domain default 設定後に helper を呼ぶ
4. 単体テストで true / false / timeout / invalid 値を確認する
5. `docs/guides/config_hook.md`, `docs/guides/postgres_docker.md`, `docs/guides/arq/redis_docker.md`, `.env.example` を更新する

## 完了基準

- [x] `FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START` で PostgreSQL Docker auto-start を上書きできる
- [x] `FAST_DOMAIN_REDIS_DOCKER_AUTO_START` で Redis Docker auto-start を上書きできる
- [x] timeout env を正の整数として検証できる
- [x] invalid env で `ValueError` が送出される
- [x] 関連 guide に明示 env と Option B 非採用方針が反映される

## 完了メモ

- `src/fast_domain/config_hooks/docker_autostart.py` を追加した
- `fast_domain.config_hook:hook_config` で fast-domain default 後に Docker auto-start env override を適用するようにした
- `.env.example`, `docs/guides/config_hook.md`, `docs/guides/postgres_docker.md`, `docs/guides/arq/redis_docker.md` を更新した
- 検証:
  - `uv run pytest tests/unit_tests/test_config_hook_standalone.py tests/unit_tests/db/test_db_bootstrap.py tests/unit_tests/test_arq_redis_startup.py -q`
  - `uv run ruff check src/fast_domain/config_hook.py src/fast_domain/config_hooks/docker_autostart.py tests/unit_tests/test_config_hook_standalone.py`

## 関連ドキュメント

- `docs/guides/config_hook.md`
- `docs/guides/postgres_docker.md`
- `docs/guides/arq/redis_docker.md`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/docs/proposals/058_fast_domain_runtime_env_autostart_policy.md`
