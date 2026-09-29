# YouTube サムネイル クライアント実装ガイド

## 概要

YouTube アセットのサムネイルには「存在するもの」と「存在しないもの」があります。  
サーバー側でサムネイルの取得可否を事前に検証し、その結果を API レスポンスで提供しています。  
クライアントはこの情報を使い、余計な外部リクエストを発生させずにサムネイルを表示できます。

---

## API レスポンスの関連フィールド

`GET /assets/items/{item_id}` などでアセットを取得した際、`type: "youtube"` のアセットには以下のフィールドが含まれます。

| フィールド | 型 | 説明 |
|---|---|---|
| `thumbnail_content_url` | `string \| null` | サーバーに保存済みのサムネイル配信 URL。存在しない場合は `null` |
| `thumbnail_url` | `string \| null` | YouTube 公式のサムネイル URL（外部 URL）。サムネイル取得前・失敗後も保持される場合がある |
| `thumbnail_sync_status` | `ThumbnailSyncStatus \| null` | サムネイル取得状態（後述） |

---

## `thumbnail_sync_status` の値一覧

OpenAPI スキーマに `ThumbnailSyncStatus` として出力されます（`enum` 型の文字列）。

| 値 | 意味 |
|---|---|
| `"none"` | 未同期（初期状態。サムネイル取得未実施） |
| `"synced"` | 自動同期済み（`thumbnail_content_url` が有効） |
| `"failed"` | 取得失敗（404 を含む全フォールバックが失敗） |
| `"manual"` | 手動アップロード済み（`thumbnail_content_url` が有効） |

### `"failed"` になる条件

サーバー側では以下のフォールバック順でサムネイルを取得します。  
いずれも失敗した場合に `"failed"` がセットされます。

1. メタデータ取得時の `thumbnail_url`
2. `https://img.youtube.com/vi/{video_id}/maxresdefault.jpg`
3. `https://img.youtube.com/vi/{video_id}/hqdefault.jpg`
4. `https://img.youtube.com/vi/{video_id}/mqdefault.jpg`

サーバー側の実装は `src/fast_domain/assets/services/thumbnail_fetch_client.py` の
`YoutubeThumbnailFetchClient.fetch`（フォールバック順は `YOUTUBE_THUMBNAIL_FALLBACKS`）を参照してください。

---

## 推奨されるクライアント実装

### サムネイル表示の優先順位

1. **`thumbnail_content_url` が存在する場合** → サーバーのローカル配信 URL を使用
2. **`thumbnail_sync_status === "failed"` の場合** → デフォルト（フォールバック）画像を使用
3. **それ以外（`"none"` など）で `thumbnail_url` が存在する場合** → YouTube 外部 URL を使用

```typescript
function getThumbnailSrc(
  asset: AssetItemYoutubeResponse,
  fallbackSrc: string,
): string {
  // 1. サーバー保存済みのサムネイルを優先
  if (asset.thumbnail_content_url) {
    return asset.thumbnail_content_url;
  }

  // 2. 取得失敗が確定している場合はデフォルト画像
  if (asset.thumbnail_sync_status === "failed") {
    return fallbackSrc;
  }

  // 3. 未同期などで外部 URL が利用可能な場合
  if (asset.thumbnail_url) {
    return asset.thumbnail_url;
  }

  // 4. それ以外もデフォルト画像
  return fallbackSrc;
}
```

### React コンポーネント例

```tsx
const FALLBACK_THUMBNAIL = "/images/no-thumbnail.png";

function YoutubeThumbnail({ asset }: { asset: AssetItemYoutubeResponse }) {
  const src = getThumbnailSrc(asset, FALLBACK_THUMBNAIL);

  return (
    <img
      src={src}
      alt={asset.title ?? "YouTube サムネイル"}
    />
  );
}
```

---

## OpenAPI / 型生成について

`ThumbnailSyncStatus` は FastAPI の OpenAPI スキーマに `enum` として自動出力されます。  
openapi-typescript などの型生成ツールを使うと、以下のような型が生成されます。

```typescript
// 自動生成される型（例）
export type ThumbnailSyncStatus = "none" | "synced" | "failed" | "manual";

export interface AssetItemYoutubeResponse {
  // ...
  thumbnail_url: string | null;
  thumbnail_content_url: string | null;
  thumbnail_sync_status: ThumbnailSyncStatus | null;
  // ...
}
```

OpenAPI の JSON スキーマは `GET /openapi.json` から取得可能です。

---

## 注意事項

- `thumbnail_url`（外部 URL）は `"failed"` の場合でも DB に残ることがあります。外部 URL に直接リクエストを送ることは避け、`thumbnail_sync_status` を確認してから使用してください。
- `thumbnail_content_url` が `null` であっても `thumbnail_sync_status` が `"none"` の場合はまだ同期が行われていない状態です（失敗が確定しているわけではありません）。
