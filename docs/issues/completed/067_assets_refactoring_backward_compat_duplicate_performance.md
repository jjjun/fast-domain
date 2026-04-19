# Issue: assets機能のリファクタリング — 後方互換残存・重複記述・パフォーマンス低下箇所

## ステータス
- **作成日**: 2026-04-18
- **完了日**: 2026-04-18
- **優先度**: 中〜高
- **複雑度**: 中
- **起点**: コードベース調査

## 概要

`src/fast_domain/assets/` 全体を調査した結果、以下の3カテゴリで改善対象を確認した。

1. **後方互換のために残されている記述 (BC)** — 使われていないコード・設計の不整合
2. **重複記述 (DUP)** — コピーペーストや同一ロジックの二重定義
3. **パフォーマンス低下箇所 (PERF)** — 不要な DB クエリ・無駄な `selectin` ロード

---

## BC: 後方互換残存

### BC-1 `ensure_unique_identity_in_session` — どのフローからも使われていない sync メソッド
- **ファイル**: `src/fast_domain/assets/services/asset_identity_service.py`
- **概要**: SQLAlchemy 1.x スタイルの `session.query()` を使う sync メソッド。**sync フロー自体が不要なのではなく**、このメソッドが実際の sync フローから参照されていないことが問題。
  - async API フロー: `ensure_unique_identity`（async）→ `asset_repo.get_by_identity`
  - sync ingestion フロー（`SyncAssetIngestionService`）: 独自の `_get_existing_asset_by_identity` → `asset_repo.get_by_identity`（sync）を直接呼ぶ
  - `ensure_unique_identity_in_session`: 上記いずれからも呼ばれておらず、単独のユニットテストのみが存在する
  - 結果として、「sync 共通サービスとして提供しようとした痕跡」のまま宙に浮いた状態になっている。
- **決定が必要な点**: このメソッドを `SyncAssetIngestionService._get_existing_asset_by_identity` の代替として統一するか（共通化）、それとも削除して sync フローの独自実装に寄せるか。
- **対応方針（暫定）**: sync ingestion フローが `ensure_unique_identity_in_session` を使うよう統合するか、または `_get_existing_asset_by_identity` に処理をまとめてこのメソッドを削除する。いずれの場合も単独テストを実際の呼び出しフローに対応したテストに書き直す。

### BC-2 `AssetItemImageModel.note` — 基底モデルと重複した孤立フィールド
- **ファイル**: `src/fast_domain/assets/models/asset_item_image.py`
- **概要**: `note` カラムが image detail モデルに独自定義されている。`AssetItemModel`（基底）にも `note` フィールドが存在し、`serialize_asset_item` は image の `note` を参照しない。他の detail モデル（audio, video）にはこのフィールドがない。`note` が基底に昇格される前の残存と思われる。
- **対応方針**: マイグレーションで `asset_item_images.note` カラムを削除し、image モデルの定義から除去する。

### BC-3 `LINK_TYPE_CHOICES` と `VALID_LINK_TYPES` の二重定義
- **ファイル**: `src/fast_domain/assets/models/asset_item_link.py`
- **概要**: 同一データを持つ定数が2つ定義されている。`LINK_TYPE_CHOICES`（tuple）は旧名で column の `info` 説明にのみ使われ、`VALID_LINK_TYPES = list(LINK_TYPE_CHOICES)` が後から追加されてバリデーション用に使われている。
- **対応方針**: `LINK_TYPE_CHOICES` を `VALID_LINK_TYPES` に統一する。

### BC-4 `thumbnail_sync_status` が string カラムのまま（未 enum 化）
- **ファイル**: `src/fast_domain/assets/models/asset_item_youtube.py`
- **概要**: `AssetVerificationStatus` は proper な `str` Enum として定義されているが、`thumbnail_sync_status` は `String(20)` のまま。`"none"`, `"synced"`, `"failed"`, `"manual"` のマジック文字列が `youtube_thumbnail_sync_service.py`, `routes.py`, `serializers.py` に散在している。
- **対応方針**: `ThumbnailSyncStatus` enum を作成し、`thumbnail_sync_status` カラムの型を `SQLEnum` に変更する。マイグレーションが必要。

### BC-5 `SyncAssetIngestionService._run_upload_file` — 非同期→同期変換のフォールバック shim
- **ファイル**: `src/fast_domain/assets/services/sync_asset_ingestion_service.py`
- **概要**: `upload_file` が async になった際の bridge として `asyncio.run()` + `ThreadPoolExecutor` のフォールバックが追加されている。`inspect.isawaitable` によるブランチ分岐で、`file_upload_service.upload_file` が sync の場合と async の場合の両方をハンドルする設計になっている。脆弱で保守しにくい。
- **対応方針**: `upload_file` の型を確定させ（現行は async のはず）、bridge を削除して直接 `asyncio.run()` に統一するか、クラス全体を async に移行する。

---

## DUP: 重複記述

### DUP-1 `get_values` static method が3つの enum クラスに同一定義
- **ファイル**: `src/fast_domain/assets/models/asset_item.py`
- **概要**: `AssetType`, `AssetVerificationStatus`, `AssetVisibility` のすべてが `get_values(enum_class)` を verbatim に定義している。
- **対応方針**: `EnumMixin` または standalone ユーティリティ関数に抽出する。

### DUP-2 `YoutubeStrategy._fetch_from_api` と `_fetch_from_api_async` — 約50行の重複
- **ファイル**: `src/fast_domain/assets/strategies/youtube_strategy.py`
- **概要**: sync (`requests`) と async (`httpx`) の2メソッドが、URL, params, `snippet` / `thumbnails` / `contentDetails` の展開ロジック, `_normalize_video_info` 呼び出しを完全に複製している。`requests` import は sync メソッド専用で、それ以外では使われていない。
- **対応方針**: `_parse_youtube_api_response(data: dict)` に共通ロジックを抽出し、sync メソッドを削除して async 版に統一する（cli/task 側は `asyncio.run` で呼ぶ）。

### DUP-3 `LinkStrategy._fetch_from_url` と `_fetch_from_url_async` — User-Agent と parse 呼び出しの重複
- **ファイル**: `src/fast_domain/assets/strategies/link_strategy.py`
- **概要**: User-Agent ヘッダー dict が両メソッドにコピーペーストされている。`_extract_metadata_from_html` 呼び出しも同じ。DUP-2 と同じ構造。
- **対応方針**: DUP-2 と同様に共通ロジックを抽出し、sync メソッドを削除する。

### DUP-4 youtube / link strategy にインライン化された永続化パターン
- **ファイル**: `src/fast_domain/assets/strategies/youtube_strategy.py`, `link_strategy.py`
- **概要**: `create_asset` の中で `session.add`, `flush`, `session.add(detail)`, `commit`, `refresh` × 2, `rollback` を手動で実行している。ファイル系 strategy は `base._persist_asset_with_detail` に委譲しているのに対して、非ファイル系の2つは独立したコピーを持っている。
- **対応方針**: base クラスの `_persist_asset_with_detail` を非ファイル系でも使えるよう汎用化し、インラインコードを削除する。

### DUP-5 `_build_client_metadata` と `_apply_verified_metadata` でフィールドリストが二重定義
- **ファイル**: `src/fast_domain/assets/services/asset_verification_service.py`
- **概要**: audio/video の検証対象フィールド（例: `["duration_ms"]`, `["width", "height", "fps", "duration_ms", "codec"]`）が build と apply の2メソッドで独立してハードコードされている。新フィールド追加時に2箇所修正が必要。
- **対応方針**: フィールドリストを `VERIFIABLE_FIELDS` 定数または dict として1箇所に集約する。

### DUP-6 youtube / link strategy の `meta.update` ブロックが同一
- **ファイル**: `src/fast_domain/assets/strategies/youtube_strategy.py`, `link_strategy.py`
- **概要**: 両 strategy で `meta.update({"created_at": ..., "source": ...})` が同一パターンで記述されている。なお `created_at` と `source` は `AssetItemModel` の DB カラムとしても存在するため、meta dict への格納は冗長な可能性がある。
- **対応方針**: base クラスで共通処理として抽出するか、meta への格納自体の必要性を検討する。

---

## PERF: パフォーマンス低下

### PERF-1 `verification_logs` が全 asset フェッチで常に `selectin` ロード
- **ファイル**: `src/fast_domain/assets/models/asset_item.py`
- **概要**: `AssetItemModel.verification_logs` に `lazy="selectin"` が設定されており、asset を読むたびに検証ログ全件が発行される。`serialize_asset_item` はこのリレーションを一切参照していない。
- **対応方針**: `lazy="noload"` または `lazy="raise"` に変更し、必要な箇所で明示的に `selectinload` オプションを渡す。

### PERF-2 `AssetItemTagModel.items` が tag 一覧フェッチで全 asset を `selectin` ロード
- **ファイル**: `src/fast_domain/assets/models/asset_item_tag.py`
- **概要**: `GET /assets/tags` でタグページを取得すると、各タグが `items` リレーションを通じて紐づく全 `AssetItemModel` を `selectin` ロードする。それぞれの asset がさらに audio/video/tags/tag_links/verification_logs を `selectin` する。人気タグがある場合に大量のオブジェクトグラフが生成される。
- **対応方針**: tag シリアライザが asset オブジェクトを使わないなら `lazy="noload"` に変更。アイテム数のカウントだけ必要なら別途集約クエリで対応する。

### PERF-3 `tag_links` が asset と tag 双方で `selectin` ロードされシリアライザで未使用
- **ファイル**: `src/fast_domain/assets/models/asset_item.py`, `asset_item_tag.py`
- **概要**: `AssetItemModel.tag_links` と `AssetItemTagModel.tag_links` が `lazy="selectin"` で毎回ロードされるが、両シリアライザとも `tag_links` を参照せず `tags` を参照する。join table 行を取得するだけの無駄クエリが毎回発行される。
- **対応方針**: `tag_links` の `lazy` を `lazy="noload"` または `lazy="raise"` に変更する。

### PERF-4 `list_purge_candidate_ids` が ID 取得のために全 ORM オブジェクトをロード
- **ファイル**: `src/fast_domain/assets/repositories/asset_item.py`
- **概要**: `await self.find(...)` で完全な `AssetItemModel` インスタンスを取得（全 `selectin` 発動）し、最後に `.id` だけ抽出して返す。`AssetVerificationService.list_candidate_ids` は列のみクエリを使って正しく実装されているため、inconsistency がある。
- **対応方針**: `select(AssetItemModel.id).where(...)` による列のみクエリに書き換える。

### PERF-5 `YoutubeThumbnailSyncService.sync_thumbnails` の N+1 クエリ
- **ファイル**: `src/fast_domain/assets/services/youtube_thumbnail_sync_service.py`
- **概要**: `_query_sync_candidates` で `AssetItemYoutubeModel` リストをロードした後、各要素に対して `self.sync_thumbnail(yt.asset_item_id)` を呼ぶ。この内部で `get_by_id` による再フェッチが発生し、N 件の候補に対して N+1 クエリが実行される。
- **対応方針**: `_query_sync_candidates` が `AssetItemModel` を join してロードするか、既ロードのオブジェクトを直接 `sync_thumbnail` に渡せるよう引数を変更する。

### PERF-6 delete / restore エンドポイントで asset を2回フェッチ
- **ファイル**: `src/fast_domain/assets/api/routes.py`
- **概要**: `delete_asset_item` と `restore_asset_item` の両エンドポイントは、`service.get_asset_detail(item_id)` でレスポンス用スナップショットを取得し、その後 `soft_delete_asset` / `restore_asset` 内でも `asset_repo.get_by_id` による再フェッチが発生する。1リクエストあたり全リレーションを含む ORM オブジェクトが2回ロードされる。
- **対応方針**: service 内の操作結果をそのまま返すか、操作後の状態を1度のフェッチで取得するよう統合する。

### PERF-7 `asset_item_id` の index 定義が detail モデル間で不整合
- **ファイル**: `src/fast_domain/assets/models/asset_item_youtube.py`, `asset_item_link.py`
- **概要**: audio / video / image の detail モデルは `asset_item_id` に `index=True` を明示しているが、youtube と link は `unique=True` のみ。PostgreSQL では UNIQUE 制約がインデックスを作成するため実害は少ないが、視覚的な一貫性と SQLite（テスト環境）での明示性が欠ける。
- **対応方針**: youtube / link の `asset_item_id` にも `index=True` を追加する（`unique=True` は維持）。

---

## 対応優先度のまとめ

| ID | カテゴリ | 優先度 | 概要 |
|---|---|---|---|
| PERF-1 | performance | 高 | verification_logs の無駄な selectin |
| PERF-2 | performance | 高 | tag.items の無駄な selectin |
| PERF-4 | performance | 高 | list_purge_candidate_ids の全ロード |
| BC-5 | backward-compat | 高 | async shim の除去 |
| BC-4 | backward-compat | 中 | thumbnail_sync_status の enum 化 |
| DUP-2 | duplicate | 中 | YoutubeStrategy 同期/非同期の統合 |
| DUP-3 | duplicate | 中 | LinkStrategy 同期/非同期の統合 |
| DUP-4 | duplicate | 中 | 永続化パターンの統合 |
| PERF-3 | performance | 中 | tag_links の無駄な selectin |
| PERF-5 | performance | 中 | sync_thumbnails の N+1 |
| PERF-6 | performance | 中 | delete/restore の二重フェッチ |
| BC-1 | backward-compat | 中 | 未使用 sync メソッドの削除 |
| BC-2 | backward-compat | 低 | image.note カラムの除去 |
| BC-3 | backward-compat | 低 | LINK_TYPE_CHOICES 統一 |
| DUP-1 | duplicate | 低 | get_values の共通化 |
| DUP-5 | duplicate | 低 | フィールドリストの集約 |
| DUP-6 | duplicate | 低 | meta.update ブロックの共通化 |
| PERF-7 | performance | 低 | index 定義の統一 |
