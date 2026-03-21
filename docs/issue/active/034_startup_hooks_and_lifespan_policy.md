# Issue #034: startup_hooks と lifespan の責務整理

## ステータス
- **作成日**: 2026-03-21
- **優先度**: 中
- **複雑度**: 中
- **状態**: Active

## 背景

`src/fast_domain/startup_hooks.py` の `ensure_redis_running()` は、`poetry run server` 実行時に `uvicorn` 起動前の前処理として呼ばれている。

- 呼び出し元: `src/fast_domain/run.py`
- 役割: ARQ 有効時に Redis Docker を自動起動する

一方で、`src/fast_domain/arq/lifespan.py` の `arq_lifespan` は FastAPI アプリ起動後に Redis pool を初期化し、`ping()` により接続確認を行う責務を持つ。

現在は次のように責務が分かれている。

1. `startup_hooks.py`
- Redis コンテナの起動可否判定
- 必要であれば Docker 経由で Redis を起動

2. `arq/lifespan.py`
- Redis pool の初期化
- 接続確認
- shutdown 時の pool close

この分離には一定の合理性があるが、起動処理が `run.py` と `lifespan.py` に分散しており、将来的に次の論点が残る。

1. Redis 自動起動を `lifespan` に統合すべきか
2. `uvicorn` 以外の起動経路でも同じ初期化ポリシーを適用したいか
3. reload 時の多重起動や副作用の責務をどこに持たせるか

## 現状整理

### 確認できた事実

1. `startup_hooks.py` は Issue #003 起源ではない
- Issue #003 は config 統合の issue
- `startup_hooks.py` は Redis auto-start を扱う Issue #016 系の実装として導入された

2. `startup_hooks.py` は `asset_runtime_check.py` 用ではない
- `asset_runtime_check.py` から `startup_hooks` の参照はない
- 現在の用途は API サーバ起動前フックに限られる

3. `lifespan` への統合は技術的には可能
- ただし、現状は「コンテナ起動」と「アプリ接続初期化」を分ける意図が読み取れる

### 現在の設計上の利点

1. Docker 起動と Redis pool 初期化の責務が分離されている
2. `arq_lifespan` は接続管理に集中できる
3. API サーバ起動前に Redis 起動失敗を検出できる

### 現在の設計上の懸念

1. 起動処理が `run.py` と `lifespan.py` に分散している
2. `fast_domain:app` を直接読む起動経路では `run.py` の前処理が効かない
3. 将来 PostgreSQL など他サービスの bootstrap を追加する場合、責務配置の一貫性を再判断する必要がある

## 検討したい方針

### 方針A: 現状維持

- `startup_hooks.py` は起動前 bootstrap
- `lifespan.py` は接続ライフサイクル管理

この場合は、責務分離を明文化し、`run.py` 依存の起動経路差異をドキュメント化する。

### 方針B: lifespan へ統合

- Redis 自動起動を `arq_lifespan` へ移す
- アプリ起動時に Redis 起動確認と pool 初期化をまとめる

この場合は、reload 時の多重起動リスク、Docker 起動失敗時のエラーハンドリング、`startup_hooks.py` 削除または縮小を整理する必要がある。

### 方針C: 共通 bootstrap レイヤーを新設

- `startup_hooks.py` と `lifespan.py` の中間に bootstrap 用の共通関数を切り出す
- `run.py` と `arq_lifespan` から同じポリシーを参照する

この場合は柔軟性は高いが、現時点ではやや過剰設計になりうる。

## 期待される動作

1. Redis 起動に関する責務の所在が明確であること
2. API サーバの主要起動経路で初期化挙動が一貫していること
3. reload 時の副作用や重複起動リスクが制御されていること
4. standalone CLI と API サーバの責務が混同されていないこと

## 実装計画

1. 現行の起動経路を整理する
- `run.py`
- `fast_domain:app` 直接起動
- `arq_lifespan`

2. `startup_hooks.py` を lifespan に移す場合の影響を洗い出す
- reload 時の挙動
- 例外処理
- テストへの影響

3. 方針を決定する
- 現状維持
- lifespan 統合
- 共通 bootstrap レイヤー化

4. 決定方針に応じて実装・テスト・docs を更新する

## 完了基準

1. `startup_hooks.py` と `arq/lifespan.py` の責務方針が明文化されている
2. 採用方針に応じたコード配置が完了している
3. 関連テストが更新されている
4. docs/issue または guides に運用上の注意が反映されている

## 関連ファイル

- `src/fast_domain/startup_hooks.py`
- `src/fast_domain/run.py`
- `src/fast_domain/arq/lifespan.py`
- `src/fast_domain/__init__.py`
- `src/fast_domain/config_hook.py`
- `tests/unit_tests/test_arq_redis_startup.py`
- `docs/issue/completed/016_arq_redis_docker_automation.md`
- `docs/issue/completed/025_fast_domain_redis_repom_integration.md`
- `docs/issue/active/033_standalone_runtime_check_and_sqlite_bootstrap.md`

## メモ

- 本 issue は `startup_hooks.py` の出自調査と、`lifespan` への統合可否に関する検討を記録するための整理 issue である
- `asset_runtime_check.py` は standalone CLI であり、本 issue の主対象ではない
