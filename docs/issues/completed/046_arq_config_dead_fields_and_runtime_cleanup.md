# Issue #046: ArqConfig の未使用設定と runtime 表示の整理

## ステータス
- **作成日**: 2026-03-29
- **完了日**: 2026-03-29
- **優先度**: 中
- **複雑度**: 中
- **状態**: Completed

## 問題説明

`ArqConfig` には guide / info で公開されている設定がある一方、現行コードでは実際の挙動に反映されていない項目が残っている。

確認できた論点:

1. Redis pool 生成で未使用の設定
- `pool_min_size`
- `pool_max_size`
- `timeout`
- `src/fast_domain/arq/dependencies.py` では `RedisSettings(host, port, database)` のみを使っており、上記 3 項目は参照されていない

2. Redis Docker bootstrap で未使用の設定
- `redis_docker_start_timeout`
- `src/fast_domain/arq/bootstrap.py` では `RedisManager.start()` を引数なしで呼んでおり、設定値が反映されていない
- `tests/unit_tests/test_arq_redis_startup.py` にも未実装 TODO が残っている

3. runtime info の表示と実処理の意味がずれている
- `fast-domain-info` は `config.arq.timeout` を表示する
- しかし疎通確認は `asyncio.wait_for(..., timeout=3)` 固定で、表示値は診断結果に影響しない
- 利用者から見ると「効いている設定」に見えてしまう

この状態だと、資料では設定可能に見える項目が実際には no-op であり、リファクタリング前提の仕様判断を誤りやすい。

## 期待される動作

- 公開する `ArqConfig` 項目は、実際に挙動へ反映されるものだけに絞るか、未実装であることを明示する
- `fast-domain-info` は実際に使っている値だけを表示する
- テストは「項目が存在する」ではなく「設定が挙動に反映される」ことを検証する

## 実装計画

1. `ArqConfig` の各項目を「実装済み」「予約済み」「削除候補」に棚卸しする
2. `pool_min_size` / `pool_max_size` / `timeout` を使うなら `get_redis_pool()` に反映する
3. 使わないなら docs / info / tests から外し、互換方針を整理する
4. `redis_docker_start_timeout` は repom 側 API と合わせて活用可否を判断する
5. `fast-domain-info` の Arq 表示を現行挙動に合わせて整理する

## 完了基準

- `ArqConfig` の公開項目と実装使用箇所の対応が明確になっている
- no-op な設定が docs / runtime info / tests に「効く設定」として残っていない
- `tests/unit_tests/test_arq_redis_startup.py` の TODO 相当が解消されるか、未対応理由が issue / docs に明記される
- `docs/guides/arq/arq_integration.md` の設定表が実装と一致する

## 関連ドキュメント

- `docs/guides/arq/arq_integration.md`
- `docs/guides/arq/redis_docker.md`
- `docs/issues/completed/034_startup_hooks_and_lifespan_policy.md`

## 関連ファイル

- `src/fast_domain/arq/config.py`
- `src/fast_domain/arq/dependencies.py`
- `src/fast_domain/arq/bootstrap.py`
- `src/fast_domain/info/cli.py`
- `tests/unit_tests/test_arq_redis_startup.py`

## 調査メモ

- `src/fast_domain/arq/dependencies.py:68-72` は `host`, `port`, `database` のみを `RedisSettings` に渡している
- `src/fast_domain/arq/bootstrap.py:15-35` では `redis_docker_start_timeout` を参照していない
- `tests/unit_tests/test_arq_redis_startup.py:86-104` に `redis_docker_start_timeout` 未実装の TODO が残っている
- `src/fast_domain/info/cli.py:20-21` の疎通確認 timeout は固定 `3` 秒
- `src/fast_domain/info/cli.py:88-94` は `config.arq.timeout` を表示しており、現在の実装と意味が揃っていない
