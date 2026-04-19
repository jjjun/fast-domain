# Issue #034: Redis bootstrap と lifespan の責務整理

## ステータス
- **作成日**: 2026-03-21
- **完了日**: 2026-03-22
- **優先度**: 中
- **複雑度**: 中
- **状態**: Completed

## 背景

現在の Redis 起動まわりは、次の 2 箇所に分かれている。

1. `src/fast_domain/run.py`
- `poetry run server` 実行時に `ensure_redis_running()` を呼ぶ
- `uvicorn` 起動前の前処理として Redis Docker の起動可否を判定する

2. `src/fast_domain/arq/lifespan.py`
- FastAPI lifespan として Redis pool を初期化する
- `ping()` で接続確認を行う
- shutdown 時に pool を close する

この構成は「infra bootstrap」と「接続ライフサイクル管理」を分ける意図としては理解できるが、実際には Redis 自動起動ポリシーが `run.py` に閉じており、アプリの主要起動経路に対して一貫していない。

## 確認できた事実

### 1. `run.py` の前処理は `poetry run server` 経路にしか効かない

- `ensure_redis_running()` は `run.py` からのみ呼ばれている
- `uvicorn fast_domain:app` や `from fast_domain import app` を使う起動経路では、この前処理は実行されない

### 2. `arq_lifespan` の責務は接続管理に限定されている

- Redis Docker の起動処理は持っていない
- 現在の責務は pool の初期化、接続確認、終了時の close に留まる

### 3. `startup_hooks.py` は standalone CLI 用ではない

- `asset_runtime_check.py` から `startup_hooks.py` は参照されていない
- 現在の用途は API サーバ起動前フックに限られる

### 4. 現行の自動起動は「完全な self-bootstrap」ではない

- `ensure_redis_running()` は `RedisManager.start()` を直接呼ぶ
- しかし `RedisManager.start()` は compose ファイル生成を行わず、生成済み前提で動く
- `repom.redis.manage.start()` のような wrapper を使った場合のみ `generate()` が先に実行される

### 5. Issue #016 の「reload 時の重複起動回避」は表現を弱めるべき

- 現実のコードで保証されているのは Redis コンテナ側の `is_running()` による再起動回避である
- `uvicorn --reload` のプロセス構造まで明示的に制御しているわけではない

### 6. `redis_docker_start_timeout` は現状未活用

- 設定値とテストは存在する
- ただし実装では `RedisManager.start()` に timeout 相当の値を渡していない

## 現状設計の評価

### 良い点

1. Redis 起動と Redis 接続管理を概念上は分離できている
2. `arq_lifespan` は接続ライフサイクルに集中していて責務が明快
3. Redis 接続失敗時は lifespan 起動時に明確に検出できる

### 問題点

1. Redis 自動起動ポリシーが `run.py` に閉じている
2. `fast_domain:app` 直起動では同じ初期化ポリシーが適用されない
3. Redis bootstrap が lifecycle 合成機構の外にあり、設計の見通しが悪い
4. compose 生成済み前提など、実際の挙動が issue / docs から読み取りにくい

## 結論

### 採用方針

`arq_lifespan` は Redis 接続管理専任のまま維持し、Redis Docker 起動は **別の bootstrap lifespan** として分離する。

すなわち、次の責務分割を採用する。

1. `redis_bootstrap_lifespan` のような新規 lifespan
- `config.arq.enable` と `config.arq.redis_docker_auto_start` を確認する
- 必要な場合のみ Redis の compose 生成と起動確認を行う
- 既に起動中なら再起動しない

2. `arq_lifespan`
- Redis pool の初期化
- `ping()` による疎通確認
- shutdown 時の pool close

### この方針を採る理由

1. `run.py` 専用の前処理をやめ、`fast_domain:app` 直起動でも同じポリシーを適用できる
2. 「infra bootstrap」と「接続ライフサイクル管理」を分離したまま、FastAPI の lifecycle 合成に統一できる
3. 将来 PostgreSQL など別サービスの bootstrap を導入する際も、同じパターンで拡張しやすい

### 採らない方針

#### A. 現状維持

- 問題の本質である「起動経路による挙動差」が残るため採らない

#### B. Redis 起動を `arq_lifespan` に直接統合

- 単一ファイル化はできるが、接続管理と infra 起動を混在させるため採らない
- 将来の bootstrap 増加時に肥大化しやすい

## 期待される最終状態

1. Redis 起動ポリシーが `run.py` ではなく app lifecycle に属している
2. `poetry run server` と `uvicorn fast_domain:app` で挙動差が減る
3. `arq_lifespan` の責務が接続管理に固定される
4. bootstrap 系処理の追加先が明確になる

## 実装方針

### Phase 1: bootstrap 責務の抽出

- `startup_hooks.py` の Redis 起動ロジックを見直す
- compose 生成を含む共通 bootstrap 関数、または lifespan を新設する
- `RedisManager.start()` 直呼びではなく、compose 未生成時の扱いを明示する

### Phase 2: lifecycle への統合

- `load_lifecycle_hooks()` の自動登録に Redis bootstrap lifespan を追加する
- 起動順は `redis_bootstrap_lifespan` → `arq_lifespan` とする
- shutdown 側で Redis コンテナ停止までは行わない

### Phase 3: `run.py` の責務縮小

- `ensure_redis_running()` 呼び出しを削除、または互換用 wrapper に縮小する
- `run.py` は `uvicorn` 起動に専念させる

### Phase 4: テストとドキュメント更新

- bootstrap lifespan の unit test を追加する
- `fast_domain:app` 直起動でも bootstrap が適用されることを確認する
- 関連ガイドと issue を更新する

## テスト観点

1. `config.arq.enable=False` では bootstrap が何もしない
2. `config.arq.redis_docker_auto_start=False` では bootstrap が何もしない
3. Redis が既に起動済みなら start を呼ばない
4. compose 未生成時でも期待どおりの bootstrap が成立する
5. bootstrap 完了後に `arq_lifespan` が pool 初期化と ping に進む
6. `fast_domain:app` 直起動経路でも同じ方針が有効になる

## 完了基準

1. Redis bootstrap の責務が `run.py` から外れている
2. `arq_lifespan` は接続管理専任として維持されている
3. app lifecycle 上で Redis bootstrap → arq 接続初期化の順序が保証されている
4. 関連テストが新方針に合わせて更新されている
5. docs / issue 上で起動ポリシーが明文化されている

## 実装結果

### 完了した内容

1. Redis bootstrap を `run.py` から除外した
- `run.py` は `uvicorn` 起動専任に整理した

2. Redis bootstrap を app lifecycle に移した
- `src/fast_domain/arq/bootstrap.py` を追加した
- `redis_bootstrap_lifespan` を `arq_lifespan` の前に自動登録する構成へ変更した

3. Redis 起動ロジックを bootstrap 側へ統合した
- `startup_hooks.py` は削除した
- `ensure_redis_running()` は `arq/bootstrap.py` に移した
- compose 生成後に Redis 起動を行うようにした

4. テストを更新した
- bootstrap lifespan の unit test を追加した
- lifecycle 自動登録順序の test を追加した
- 既存の Redis startup test を新構成に合わせて更新した

### Issue #034 として残さないもの

- `redis_docker_start_timeout` の活用は未対応
- ただしこれは「責務整理」ではなく Redis manager API 拡張側の論点であり、本 issue の完了条件には含めない

## 関連ファイル

- `src/fast_domain/run.py`
- `src/fast_domain/arq/bootstrap.py`
- `src/fast_domain/arq/lifespan.py`
- `src/fast_domain/__init__.py`
- `tests/unit_tests/test_arq_redis_startup.py`
- `tests/unit_tests/arq/test_bootstrap.py`
- `tests/unit_tests/arq/test_lifespan.py`
- `tests/unit_tests/test_lifecycle_hooks.py`
- `docs/issues/completed/016_arq_redis_docker_automation.md`
- `docs/issues/completed/025_fast_domain_redis_repom_integration.md`

## メモ

- 本 issue の主眼は「どこで Redis を起動するか」ではなく、「どの起動経路でも一貫した bootstrap policy を適用できる責務配置にすること」である
- standalone CLI は本 issue の主対象ではない
- 必要であれば将来、Redis 以外の bootstrap も同じ lifecycle パターンへ寄せる
