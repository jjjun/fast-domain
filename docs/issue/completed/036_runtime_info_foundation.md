# Issue #036: runtime info foundation の追加

## ステータス
- **作成日**: 2026-03-27
- **完了日**: 2026-03-27
- **優先度**: 中
- **複雑度**: 中
- **状態**: Completed

## 背景

fast-domain の基礎情報を API と CLI の両方から取得できる基盤が必要だった。

主な対象:

- DB サイズ
- アセット群サイズ
- fast-domain の基本パスと feature 状態

## 実装内容

### 追加

- `src/fast_domain/info/__init__.py`
- `src/fast_domain/info/service.py`
- `src/fast_domain/info/schemas.py`
- `src/fast_domain/info/routes.py`
- `src/fast_domain/info/cli.py`
- `src/fast_domain/info/tasks/__init__.py`
- `src/fast_domain/info/tasks/fast_domain.py`

### 削除

- `src/fast_domain/scripts/fast_domain_info.py`
- `src/fast_domain/tasks/fast_domain.py`

### 更新

- `src/fast_domain/config_hook.py`
  - `fast_domain.info.tasks` を task package に追加
  - `fast_domain.info` router を hook 適用時に追加
- `pyproject.toml`
  - `fast-domain-info` の script 参照先を `fast_domain.info.cli:main` に変更

## 実装結果

### API

- `GET /info` を追加
- 次をまとめて返す
  - `app`
  - `database`
  - `assets`

### DB 情報

- SQLite: DB ファイルサイズを取得
- PostgreSQL: `pg_database_size(current_database())` を取得
- 接続不能時は `status=unavailable` で graceful に返す

### asset 情報

- 論理サイズ
  - `logical_total_size_bytes`
  - `active_total_size_bytes`
  - `deleted_total_size_bytes`
  - `by_type`
- 物理サイズ
  - `filesystem_size_bytes`
  - `filesystem_file_count`

### CLI / invoke

- `poetry run invoke fast-domain.info` で runtime 情報を表示
- Windows 環境での `UnicodeEncodeError` を避けるため、出力を ASCII 中心に整理

## テスト

追加・更新:

- `tests/unit_tests/test_fast_domain_info.py`
- `tests/integration_tests/test_info_routes.py`
- `tests/unit_tests/invoke/test_loader.py`

確認済み:

- `tests/unit_tests/invoke/test_loader.py`
- `tests/unit_tests/test_config.py`
- `tests/unit_tests/test_routes.py`
- `tests/unit_tests/test_fast_domain_info.py`
- `tests/integration_tests/test_info_routes.py`

## 完了基準

- [x] 共通 service から DB サイズと asset サイズを取得できる
- [x] `GET /info` で JSON 取得できる
- [x] `poetry run invoke fast-domain.info` で同じ基礎情報を表示できる
- [x] PostgreSQL/SQLite のどちらでも graceful に扱える
- [x] assets 無効時でも API/CLI が落ちずに意味のある応答を返せる
- [x] Windows コンソールで `UnicodeEncodeError` を起こさない

## 関連ファイル

- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/info/service.py`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/info/routes.py`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/info/cli.py`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/info/tasks/fast_domain.py`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/src/fast_domain/config_hook.py`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/tests/unit_tests/test_fast_domain_info.py`
- `C:/Users/jj/Desktop/workspace_main/projects/fast-domain/tests/integration_tests/test_info_routes.py`
