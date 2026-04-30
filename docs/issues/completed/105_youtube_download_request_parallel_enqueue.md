# Issue: YouTube download request parallel enqueue

## ステータス

- **作成日**: 2026-04-30
- **状態**: completed
- **優先度**: 中
- **複雑度**: 低

## 問題説明

`POST /assets/youtubes/{item_id}/download-request` は asset 単位で
`assets.youtube.download` を ARQ に enqueue するが、内部で使う
`enqueue_invoke_task()` は TaskLog の task 名単位の重複実行チェックを使っていた。

そのため、別の YouTube download job が `queued` / `running` の間に別 asset の
download request を受けると、同名 task の重複として enqueue が失敗し、対象 asset が
`failed` になり得た。

## 期待される動作

YouTube download request は item-scoped job なので、同名 task であっても別 asset の
job は登録できる。通常の `/tasks/{task_name}/run` 経由の重複防止は維持する。

## 実装内容

1. `enqueue_invoke_task_allowing_duplicate_task_log()` を追加した。
2. この helper 経由のときだけ TaskLog 作成時の `check_duplicate` を無効化した。
3. `POST /assets/youtubes/{item_id}/download-request` から
   duplicate allowed helper を使うようにした。
4. unit / integration test で、YouTube download request が duplicate allowed で
   enqueue されることを固定した。

## 完了基準

- [x] 通常 task API の重複防止契約を変えない
- [x] YouTube download request は item-scoped job として同名 task の複数 enqueue を許可する
- [x] assets pytest baseline が通る

## 検証

```bash
poetry run pytest tests/unit_tests/invoke/test_invoke_service.py tests/unit_tests/assets/test_youtube_tasks.py tests/unit_tests/assets/test_asset_serializers.py tests/integration_tests/assets/test_asset_crud_endpoints.py tests/integration_tests/assets/test_youtube_download_service.py --no-cov -q
```

Result: 50 passed

```bash
poetry run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov -q
```

Result: 287 passed, 1 skipped

```bash
poetry run pytest tests/unit_tests/invoke --no-cov -q
```

Result: 99 passed

```bash
poetry run python -m fast_domain.scripts.youtube_asset_download_e2e
```

Result: completed

Notes:

- Created temporary YouTube asset `asset_id=76`.
- Verified modes: `normal`, `audio_only`, `video_only`, `split_av`.
- Verified media delivery URLs returned bytes.
- Soft delete and purge completed with `retention_days=0`.

## 関連ドキュメント

- [Assets API And Lifecycle](../../guides/assets/api_and_lifecycle.md)
- [YouTube download request lifecycle status](104_youtube_download_request_lifecycle_status.md)
