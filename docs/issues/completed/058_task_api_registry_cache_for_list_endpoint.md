# Issue: #058 task 一覧 API の task registry 再構築を起動時キャッシュへ置き換える
## ステータス

- 作成日: 2026-04-02
- 完了日: 2026-04-02
- 優先度: 高
- 状態: Completed

## 背景

`GET /tasks` のたびに task package の探索と import が再実行されており、task 数の増加に応じて API の体感速度が悪化していた。

実際の処理は単なる一覧取得ではなく、毎回次のような重い初期化を含んでいた。

- feature declaration を含む task package 解決
- task module import
- `Collection` / `Task` の再構築
- API 公開対象 task の再抽出
- module 単位の task load ログ出力

このため、`GET /tasks` が遅いだけでなく、`POST /tasks/{task_name}/run` の task lookup も同じ前処理コストを毎回負担していた。

## 採用方針

- task registry は process-local cache として保持する
- registry は server 起動時に 1 回だけ build する
- API の task 一覧と task lookup は同じ registry を参照する
- task 定義変更後は手動 task `tasks.refresh-registry` で refresh する
- 開発環境と本番環境で挙動は分岐しない
- cache miss 時の自動 build は行わない
- registry 未初期化時の API は `503 Service Unavailable` を返す
- module 単位の詳細 load ログは `DEBUG` に下げる

## 実装内容

### 1. task registry の追加

- `src/fast_domain/invoke/registry.py` を追加
- `TaskRegistrySnapshot` と `CachedTaskMetadata` を定義
- 起動時 build 用の `task_registry_lifespan()` を追加
- `refresh_task_registry()` / `get_task_registry()` / `clear_task_registry()` を追加

### 2. loader の責務整理

- `src/fast_domain/invoke/loader.py` を整理し、`load_task_collection_from_config()` を追加
- `Collection` 構築と `Program` 構築を分離
- package 追加時に既存 namespace を merge できるよう修正
- `Loaded X tasks from ...` ログを `DEBUG` へ変更

### 3. API / service の cache 参照化

- `src/fast_domain/invoke/service.py` は毎回 loader を呼ばず registry を参照する構成へ変更
- `GET /tasks` は cached metadata を返す
- `POST /tasks/{task_name}/run` の task lookup も cached registry を使う
- `src/fast_domain/invoke/api/routes.py` は registry 未初期化時に `503` を返すよう変更

### 4. 起動時 warmup と手動 refresh task

- `src/fast_domain/__init__.py` で invoke registry lifecycle を自動登録
- `src/fast_domain/invoke/tasks/tasks.py` に `tasks.refresh-registry` を追加
- API と手動 task の両方で同じ registry refresh 実装を共有

### 5. テスト更新

- `tests/unit_tests/invoke/test_registry.py` を追加
- invoke service / loader / lifecycle / route 関連テストを registry 前提へ更新
- `503` 応答と startup build の挙動を検証するテストを追加

## 検証

実装中の targeted test:

```bash
poetry run pytest tests/unit_tests/invoke/test_registry.py tests/unit_tests/invoke/test_invoke_service.py tests/unit_tests/invoke/test_loader.py tests/unit_tests/test_lifecycle_hooks.py tests/integration_tests/invoke/test_invoke_routes.py tests/integration_tests/invoke/test_invoke_auth_routes.py -q
```

- 結果: 52 passed

その後、全体テストも通過を確認済み。

## 変更後の運用

- 通常の API 利用では startup 済み registry を参照する
- task 定義を変更した場合は `tasks.refresh-registry` を実行して registry を更新する
- startup に失敗した状態で registry が無い場合、`/tasks` と `/tasks/{task_name}/run` は `503` を返す

## 残タスク

必須の残タスクはなし。

任意のフォローアップ候補:

- `docs/guides/invoke/README.md` など invoke guide へ registry 起動時 build と `tasks.refresh-registry` の運用を追記する
- 必要であれば registry 件数や build 時刻を確認する運用向け情報を追加する
