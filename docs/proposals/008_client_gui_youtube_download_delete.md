# Proposal #008: Client GUI で YouTube download 済み media 削除を提供する

## Metadata

| Item | Value |
|------|---|
| ID | 008 |
| Target package | `client GUI / downstream project` |
| Type | `contract` |
| Status | `proposed` |
| Created | 2026-05-01 |
| Updated | 2026-05-01 |

---

## Summary

fast-domain に YouTube asset の download 済み media だけを削除する admin API が追加された。client GUI 側では、YouTube asset 詳細または一覧の操作としてこの API を提供し、誤って download した media を asset 本体ごと消さずに削除できるようにする。

この proposal は client GUI 側の実装者に渡すための API contract / UX / error handling / rollout notes を整理する。fast-domain 側の DB schema 変更は不要で、GUI は既存の asset response field と新規 delete endpoint を利用する。

---

## Background

fast-domain の YouTube asset download 機能では、`yt-dlp` で取得した media file を親 YouTube asset が所有する file として保存する。これまでは download 済み media だけを削除する入口がなく、誤 download の修正には asset 全体の soft delete / purge が必要だった。

fast-domain 側では以下が追加された。

- `DELETE /assets/youtubes/{item_id}/download`
- `assets.youtube.delete-downloads`

client GUI 側では、管理者が asset metadata / thumbnail / tags / source / visibility を残したまま、download 済み media だけを削除する操作を提供する必要がある。

---

## Current state and problem

### Current state

YouTube asset response には download 状態と download media URL が含まれる。

主な field:

- `type`
- `id`
- `title`
- `youtube_url`
- `thumbnail_content_url`
- `download_requested`
- `download_mode`
- `download_status`
- `download_content_url`
- `download_audio_content_url`
- `download_video_content_url`
- `download_task_log_id`
- `download_arq_job_id`
- `download_requested_at`
- `download_started_at`
- `download_finished_at`
- `download_error`

download media が存在する場合、GUI は以下のいずれかを表示している可能性がある。

- 再生リンク
- download status
- download request / cancel control
- file 存在を示す badge

### Problem

誤って download した media を削除する操作が GUI にない場合、管理者は API を直接叩くか、asset 全体を削除するしかない。asset 全体を削除すると metadata / thumbnail / tags / source / visibility まで失われるため、運用上の意図に合わない。

また、download 済み media の削除後は `download_requested=false` に戻るため、GUI が stale な response を使い続けると、削除済み media への link や古い status が残って見える。

---

## Proposed change

### Proposal

client GUI に「download 済み media を削除」操作を追加する。

推奨配置:

- YouTube asset detail 画面の download section
- YouTube asset 一覧の row action または overflow menu
- download media が存在する asset だけに表示する

表示条件:

- `item.type === "youtube"`
- `download_content_url` / `download_audio_content_url` / `download_video_content_url` のいずれかが truthy
- `download_status` が `queued` / `processing` / `manual` ではない
- 現在の user が admin 操作を実行できる画面にいる

API call:

```http
DELETE /assets/youtubes/{item_id}/download
```

成功 response:

```json
{
  "item": {
    "id": 123,
    "type": "youtube",
    "download_requested": false,
    "download_status": "none",
    "download_content_url": null,
    "download_audio_content_url": null,
    "download_video_content_url": null,
    "download_task_log_id": null,
    "download_arq_job_id": null,
    "download_requested_at": null,
    "download_started_at": null,
    "download_finished_at": null,
    "download_error": ""
  },
  "file_deleted": true,
  "status": "deleted"
}
```

GUI は成功 response の `item` で local state / cache を置き換える。追加の `GET /assets/items/{id}` は原則不要だが、既存 data fetching policy が再取得前提なら invalidate / refetch でもよい。

確認 dialog:

- 操作前に confirm を出す
- 文言は「YouTube asset は残り、download 済み media file だけを削除する」ことが分かる内容にする
- 「thumbnail、metadata、tag は削除されない」ことを補足する

推奨文言:

```text
download 済み media を削除します。YouTube asset、metadata、thumbnail、tag は残ります。この asset は自動再 download 対象から外れます。
```

成功後の表示:

- media player / download link を非表示にする
- `download_status` を `none` として表示する
- `download_requested` toggle がある場合は off にする
- 必要に応じて toast: `download 済み media を削除しました`

error handling:

- `401`: login expired として auth flow へ誘導
- `403`: admin 権限がない旨を表示
- `404`: asset が存在しない、または YouTube asset ではないため一覧を再取得
- `409`: 状態競合。`queued` / `processing` / `manual` の可能性があるため item を再取得し、現在 status を表示する
- `500`: 汎用 error 表示。retry できる導線を残す

`409` の場合の表示例:

```text
現在の download 状態では media を削除できません。状態を更新してから再試行してください。
```

### Non-goals

- client GUI 側で file path を扱うこと
- storage path を API response に追加すること
- YouTube asset 全体の delete / purge UI をこの proposal で変更すること
- `processing` 中の `yt-dlp` job を GUI から強制停止すること
- `manual` 状態の operator 管理 media を GUI から削除すること

---

## Impact

### Impact on target package

client GUI 側で必要な変更:

- API client に `deleteYoutubeDownload(itemId)` 相当を追加
- YouTube asset type の download section に delete action を追加
- success response の `item` で cache / state を更新
- `409` / `404` 時に item list または detail を refetch
- 操作前 confirm と操作後 toast / error UI を追加

既存 UI への影響:

- download media がない asset では新しい action を表示しないため、通常表示への影響は小さい
- download 済み asset では delete action が増える
- 削除後は download link / player が消え、download request 操作が再度可能になる

### Impact on fast-domain

fast-domain 側は実装済みの endpoint を提供するだけで、追加の schema migration は不要。

関連 fast-domain contract:

- `DELETE /assets/youtubes/{item_id}/download`
- `AssetItemYoutubeDownloadDeleteResponse`
- `AssetItemYoutubeResponse.download_*_content_url`
- `AssetItemYoutubeResponse.download_status`
- `AssetItemYoutubeResponse.download_requested`

---

## Migration or rollout notes

DB migration:

- 不要
- 既存の YouTube download lifecycle / storage path columns を reset するだけ
- 新規 table / column / enum value は追加しない

Rollout:

1. fast-domain 側の更新版を deploy する
2. GUI 側で endpoint availability を前提に delete action を追加する
3. 古い fast-domain server と併用する可能性がある環境では、`DELETE` が `404` / `405` になった場合に「server が未対応」と表示する
4. 操作後は response `item` で state を更新し、必要なら asset detail を refetch する

Compatibility:

- 既存 asset response field は後方互換
- 新規 response model は delete endpoint 専用
- `download_mode` は削除後も維持されるため、再 download 時の default UI にそのまま使える

Operational notes:

- この操作は file の物理削除を伴う
- 削除後に同じ asset を再 download するには、GUI から download request を再実行する
- `queued` / `processing` の場合は先に queue cancel / completion を待つ運用にする

---

## Related files

fast-domain:

- `src/fast_domain/assets/api/routes.py`
- `src/fast_domain/assets/schemas/asset_item.py`
- `src/fast_domain/assets/services/youtube_download_service.py`
- `src/fast_domain/assets/tasks/assets/youtube.py`
- `docs/guides/assets/README.md`
- `docs/guides/assets/api_and_lifecycle.md`
- `docs/issues/completed/109_youtube_downloaded_media_delete.md`

target project examples:

- `src/api/assets*`
- `src/features/assets*`
- `src/components/assets*`
- `src/pages/admin/assets*`

---

## Discussion log

### 2026-05-01

- fast-domain 側に YouTube download 済み media の partial delete API / task を追加した。
- DB migration は不要と確認した。
- client GUI 側では、download 済み media の存在時のみ delete action を出し、成功 response の `item` で state を更新する方針とする。

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
