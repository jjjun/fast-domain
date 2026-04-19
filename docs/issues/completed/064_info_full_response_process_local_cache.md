# Issue #064: /info 全体レスポンスの process-local cache 導入

## ステータス

- 作成日: 2026-04-11
- 完了日: 2026-04-11
- 優先度: 中
- 複雑度: 中
- 状態: Completed

## 問題説明

`GET /info` は重い項目を個別に cache していたが、endpoint 全体のレスポンスは毎回組み立て直していた。

既存の個別 cache:

- `app.task_log_count`
  - 12 時間 TTL の process-local cache
- `assets.filesystem_*`
  - upload root ごとの 12 時間 TTL の process-local cache

この状態でも高コストな filesystem 走査は抑えられていたが、同一 query 条件の連続呼び出しでも service 全体は毎回実行されていた。

## 実装内容

1. `/info` 全体レスポンス用の process-local cache を追加

- 実装場所は `src/fast_domain/info/service.py`
- cache payload は `RuntimeInfo`
- TTL は 60 秒

2. query 条件ごとの cache key を導入

- cache key は `(include_assets_fs, include_database_size)` の組で管理
- query 条件が異なる場合は別 cache として扱う

3. 既存の個別 cache は維持

- 初期段階では二重 cache を許容し、全体 cache を先に導入した
- `task_log_count` と `assets filesystem` の個別 cache は引き続き有効

4. テストを追加

- unit test
  - 同一 query 条件で response cache が使われること
  - query 条件で cache が分離されること
  - TTL 超過後に再計算されること
- integration test
  - 同一 query の連続リクエストで下位 collect が再実行されないこと
  - query 条件差分で別 cache になること

## 実装結果

1. 同一 query 条件の `GET /info` は process-local の全体レスポンス cache を使う
2. `include_assets_fs` または `include_database_size` が異なる場合は別 cache として扱う
3. 既存の個別 cache を壊さずに全体 cache を追加できた

## 検証

- `poetry run pytest tests/unit_tests/test_fast_domain_info.py -v`
- `poetry run pytest tests/integration_tests/test_info_routes.py -v`

## 関連ファイル

- `src/fast_domain/info/service.py`
- `tests/unit_tests/test_fast_domain_info.py`
- `tests/integration_tests/test_info_routes.py`
- `docs/guides/info/README.md`
