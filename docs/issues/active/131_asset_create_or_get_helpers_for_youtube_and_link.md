# Issue: asset の create-or-get helper を fast-domain に追加する（YouTube / Link）

## ステータス
- **作成日**: 2026-05-17
- **優先度**: 中
- **複雑度**: 中

## 問題説明

mine-py の複数ドメイン（`clip_anchor` / `video_studio` / `zoo_media`）が、外部 URL から汎用 asset を「あれば再利用、無ければ新規作成」する同一フローを必要としている。
現状 fast-domain 側に該当する公開 API が無いため、mine-py 側に一時的なヘルパー [`src/mine_py/assets/asset_create_helpers.py`](../../../../mine-py/src/mine_py/assets/asset_create_helpers.py) を置き、3ドメインから import している。

ファイル冒頭の docstring も次のとおり、暫定であることが明記されている。

> These live in mine-py until the equivalent helpers are available in fast-domain.

これは mine-py の domain 固有ロジックではなく、生成される record が fast-domain 標準の `AssetItemModel` / `AssetItemYoutubeModel` / `AssetItemLinkModel` であるため、fast-domain 側に置くべき汎用機能と判断した。

mine-py 側にはすでに対応 proposal が起票されている。

- [mine-py docs/proposals/043_fast_domain_asset_create_helpers.md](../../../../mine-py/docs/proposals/043_fast_domain_asset_create_helpers.md)

### 現状 fast-domain 側のギャップ

`fast_domain/assets/` を確認した結果、以下が未提供である:

- **`AssetIdentityService.find_existing_asset(...)` 相当が無い**
  - 既存の `AssetIdentityService.ensure_unique_identity(...)` は「重複なら例外」を返すのみで、「あれば再利用」用途には使えない。
- **`AssetCreateService` の create-or-get バリアントが無い**
  - `AssetCreateService.create_asset(...)` は常に新規作成し、識別子重複時は `DuplicateResourceError` を投げる。get-or-create セマンティクスは存在しない。
- **YouTube video id 抽出が public でない**
  - `YoutubeStrategy._extract_video_id_from_url` 系のロジックは private で、project 側からは regex を別途持つしかない。

### 重複の影響

3ドメインで同一フローが反復され、過去には次のドリフトが発生していた:

- `deleted_at IS NULL` フィルタの有無
- `AssetType.YOUTUBE` 種別フィルタの有無
- title 既定値（`f"YouTube Video: {video_id}"`）や metadata fallback の扱い
- `AssetItemYoutubeModel` の field population

これらは asset 本体の責務であり、project / domain 側で再実装すべきものではない。

## 期待される動作

fast-domain 側で次の public API を提供し、mine-py 側の暫定ヘルパーを撤去できる状態にする。

### 1. `AssetIdentityService.find_existing_asset(...)`

```python
class AssetIdentityService:
    @staticmethod
    def find_existing_asset(
        session: Session,
        *,
        identity_type: str,
        identity_key: str,
        type: AssetType | None = None,
        include_deleted: bool = False,
    ) -> AssetItemModel | None: ...
```

- `deleted_at IS NULL` を既定で適用する（`include_deleted=True` で解除）。
- `AssetType` 一致を任意で追加できる。
- sync session を受け取る形（既存の create flow が sync session を多用しているため）と、必要なら async 版を追加する。

### 2. `AssetCreateService.get_or_create_youtube_asset(...)` / `get_or_create_link_asset(...)`

```python
class AssetCreateService:
    async def get_or_create_youtube_asset(
        self,
        session: Session,
        *,
        video_url: str | None = None,
        video_id: str | None = None,
        source: str,
        title: str | None = None,
        note: str = "",
        meta_extra: dict[str, Any] | None = None,
        visibility: AssetVisibility = AssetVisibility.AUTHENTICATED,
        download_requested: bool | None = None,
        download_mode: YoutubeDownloadMode | None = None,
    ) -> tuple[AssetItemModel, dict[str, Any]]: ...

    async def get_or_create_link_asset(
        self,
        session: Session,
        *,
        url: str,
        source: str,
        link_type: str = "news",
        title: str | None = None,
        note: str = "",
        meta_extra: dict[str, Any] | None = None,
        visibility: AssetVisibility = AssetVisibility.AUTHENTICATED,
    ) -> tuple[AssetItemModel, dict[str, Any]]: ...
```

- 戻り値は `(AssetItemModel, metadata: dict)` を維持する（mine-py 側の現状シグネチャと整合）。
- `source` は必須。既存 asset 再利用時は `asset_items.source` を **上書きしない**（mine-py 側 AGENTS.md / CLAUDE.md の運用ルールと一致）。
- 重複検出は `AssetIdentityService.build_youtube_identity` / `build_link_identity` を経由する。
- Link 側は metadata 取得失敗時 (`LinkStrategy.fetch_metadata_async` の例外) を空 metadata として吸収する。

### 3. YouTube id helper の公開

```python
class YoutubeStrategy:
    @staticmethod
    def extract_video_id(url: str) -> str | None: ...

    @staticmethod
    def is_valid_video_id(video_id: str) -> bool: ...
```

- 既存の private regex を public method として整理する。
- project 側で重複していた regex `(?:youtube\.com/watch\?.*v=|youtu\.be/|youtube\.com/embed/|youtube\.com/v/)([A-Za-z0-9_\-]{11})` を撤去できる粒度にする。

## 実装計画

1. 既存実装の棚卸し
   - `fast_domain/assets/strategies/youtube_strategy.py` の private video id 抽出ロジックを確認
   - `fast_domain/assets/services/asset_identity_service.py` の現行 contract を確認（`build_youtube_identity` / `build_link_identity` / `ensure_unique_identity`）
   - mine-py `src/mine_py/assets/asset_create_helpers.py` を一次参考実装として読む
2. `AssetIdentityService.find_existing_asset` を追加
   - guide: `docs/guides/assets/api_and_lifecycle.md` の lookup セクションに位置づけ
   - 単体テストを `tests/feature/assets/services/` 配下に追加
3. `YoutubeStrategy.extract_video_id` / `is_valid_video_id` を public 化
   - 既存 private 利用箇所を public method 経由に置き換え（外向け挙動は変えない）
4. `AssetCreateService.get_or_create_youtube_asset` 追加
   - YoutubeStrategy.fetch_metadata_async を再利用
   - title default / `AssetItemYoutubeModel` 構築は既存 strategy.create_asset とロジックを共有できるように整理（重複生成を避ける）
   - `download_requested` / `download_mode` は optional 引数として伝搬
5. `AssetCreateService.get_or_create_link_asset` 追加
   - LinkStrategy.fetch_metadata_async 失敗時は空 metadata で続行
   - `AssetItemLinkModel.site_name` を metadata から補完
6. guide 更新
   - `docs/guides/assets/api_and_lifecycle.md` または `docs/guides/assets/usage.md` に create-or-get の節を追加
   - `docs/guides/assets/README.md` から導線
7. mine-py 移行ガイド
   - mine-py 側 helper を撤去できるよう、移行手順を本 issue または guide に記載
   - mine-py 側で `extract_youtube_video_id` / `is_youtube_url` を fast-domain に置き換える際の import パスを明示
8. テスト
   - 識別子既存 → 再利用、識別子未存在 → 新規作成、`deleted_at` 設定済み → 既定では再利用しない、`source` 上書きしない、の 4 ケースを単体テストでカバー
   - link strategy 失敗時のフォールバックを 1 ケース追加

## 完了基準

- 上記の public API が `fast_domain.assets.services` から import できる
- guide が更新され、create-or-get の用途と reuse セマンティクスが明文化されている
- 単体テストが green（識別子再利用 / 新規作成 / soft delete / source 上書き禁止 / link metadata 失敗フォールバック）
- mine-py の `src/mine_py/assets/asset_create_helpers.py` および対応 3 ドメインを fast-domain API に切り替えても挙動が変わらないことが、mine-py 側で確認可能なシグネチャになっている
- mine-py 側 proposal #043 をクローズできる状態である

## 関連ドキュメント

- mine-py proposal: [mine-py docs/proposals/043_fast_domain_asset_create_helpers.md](../../../../mine-py/docs/proposals/043_fast_domain_asset_create_helpers.md)
- mine-py 暫定実装: [mine-py src/mine_py/assets/asset_create_helpers.py](../../../../mine-py/src/mine_py/assets/asset_create_helpers.py)
- mine-py 利用元:
  - [mine-py src/domains/clip_anchor/services/clip_anchor_sync_service.py](../../../../mine-py/src/domains/clip_anchor/services/clip_anchor_sync_service.py)
  - [mine-py src/domains/video_studio/services/video_studio_youtube_asset_service.py](../../../../mine-py/src/domains/video_studio/services/video_studio_youtube_asset_service.py)
  - [mine-py src/domains/zoo_media/services/zoo_news_intake_service.py](../../../../mine-py/src/domains/zoo_media/services/zoo_news_intake_service.py)
- fast-domain 既存実装:
  - [src/fast_domain/assets/services/asset_identity_service.py](../../../src/fast_domain/assets/services/asset_identity_service.py)
  - [src/fast_domain/assets/services/asset_create_service.py](../../../src/fast_domain/assets/services/asset_create_service.py)
  - [src/fast_domain/assets/strategies/youtube_strategy.py](../../../src/fast_domain/assets/strategies/youtube_strategy.py)
  - [src/fast_domain/assets/strategies/link_strategy.py](../../../src/fast_domain/assets/strategies/link_strategy.py)
- fast-domain guide: [docs/guides/assets/README.md](../../guides/assets/README.md)
