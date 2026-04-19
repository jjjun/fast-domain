# Issue #063: /info の応答項目見直しによる遅延削減

## ステータス

- 作成日: 2026-04-10
- 完了日: 2026-04-11
- 優先度: 中
- 複雑度: 中
- 状態: Completed

## 問題説明

`GET /info` は dashboard 初期表示で呼ばれるが、assets upload root の filesystem 走査や DB サイズ取得が重く、環境によって高遅延になっていた。

Issue #063 では以下を解決済みと整理した。

1. assets filesystem 集計を process-local の長時間 cache に載せる
2. `include_database_size` の既定値を `false` にして PostgreSQL サイズ取得を opt-in にする
3. `/info` 既定レスポンスから logical/active/deleted/by_type 系の集計を外す

今回のフォローアップでは、その cache 運用を外から確認できるように、`GET /info` に次回 cache 更新予定時刻を追加した。

## 実装内容

1. `assets.filesystem_cache_refresh_at` を `GET /info` レスポンスへ追加

- UTC の ISO 8601 文字列で返す
- assets filesystem 集計 cache の次回更新予定時刻を表す
- `include_assets_fs=false` のときは `null`

2. assets filesystem cache の内部表現を拡張

- TTL 判定用の monotonic 時刻に加えて、API 応答用の次回更新予定時刻を保持するようにした
- これにより cache hit 時も同じ更新予定時刻を安定して返せる

3. guide と test を更新

- `docs/guides/info/README.md` を現行仕様ベースで再作成
- unit test で cache 生成・cache hit・scan skip を固定
- integration test で `/info` のレスポンス契約を固定

## 実装結果

1. `GET /info` は assets filesystem cache の次回更新予定時刻を返す
2. `include_assets_fs=false` では filesystem 走査を行わず、更新予定時刻は `null`
3. 既存の軽量化方針を壊さずに対象 unit / integration test が通過

## 検証

- `poetry run pytest tests/unit_tests/test_fast_domain_info.py -v`
- `poetry run pytest tests/integration_tests/test_info_routes.py tests/integration_tests/test_info_auth_routes.py -v`

## 関連ファイル

- `src/fast_domain/info/service.py`
- `src/fast_domain/info/schemas.py`
- `tests/unit_tests/test_fast_domain_info.py`
- `tests/integration_tests/test_info_routes.py`
- `docs/guides/info/README.md`
