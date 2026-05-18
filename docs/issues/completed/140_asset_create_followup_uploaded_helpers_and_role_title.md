# Issue: uploaded asset create-or-link helper と role-aware title resolver を追加する

## ステータス
- **作成日**: 2026-05-18
- **完了日**: 2026-05-18
- **優先度**: 中
- **複雑度**: 中

## 取り込み判断
mine-py proposal #050 は、既存実装との差分に限って fast-domain に取り込む価値がある。

YouTube / Link の create-or-get は #131 で実装済みで、現行 `AssetCreateService` に `get_or_create_youtube_asset(...)` と `get_or_create_link_asset(...)` が存在する。そのため、proposal #050 のうち fast-domain 未吸収の論点は主に次の 2 点に絞る。

1. sync `Session` 前提で uploaded image / uploaded video を create-or-link する薄い public API
2. parent title / role label / asset label から display title を組み立てる role-aware title resolver

metadata composition は proposal の方針どおり、`meta_extra` を受け取るだけに留め、project 固有の source timestamp 生成は consumer project に残す。

## 問題説明
mine-py の `src/domains/ani_video/services/_asset_create_helpers.py` には、uploaded image / uploaded video / link / YouTube の create-or-reuse 周辺処理が残っている。

fast-domain 側には既に以下がある。

- `AssetIdentityService.find_existing_asset(...)`
- `AssetCreateService.get_or_create_youtube_asset(...)`
- `AssetCreateService.get_or_create_link_asset(...)`
- `SyncAssetIngestionService.create_or_link_image_from_bytes(...)`
- `SyncAssetIngestionService.create_or_link_image_from_url(...)`
- `AssetCreateService.create_file_backed_asset(...)`
- `AssetTitleService.resolve_upload_title(...)`

残る問題:

- uploaded image / video を sync `Session` で create-or-link する分かりやすい public API が不足している
- video uploaded file の create-or-link が image ingestion と同じ粒度で扱えない
- role-aware display title 生成が project 側に重複しやすい
- soft-deleted identity、upload cleanup、`source` 明示、`meta_extra` の扱いを fast-domain 側の契約に寄せきれていない

## 期待される動作
uploaded file 用の create-or-link helper を追加する。

候補 API:

```python
async def get_or_create_uploaded_image_asset(
    session: Session,
    *,
    file: UploadFile,
    upload_group: str | None,
    source: str,
    title: str | None = None,
    note: str = "",
    meta_extra: dict[str, Any] | None = None,
    visibility: AssetVisibility = AssetVisibility.AUTHENTICATED,
    width: int = 0,
    height: int = 0,
) -> AssetItemModel: ...

async def get_or_create_uploaded_video_asset(
    session: Session,
    *,
    file: UploadFile,
    upload_group: str | None,
    source: str,
    title: str | None = None,
    note: str = "",
    meta_extra: dict[str, Any] | None = None,
    visibility: AssetVisibility = AssetVisibility.AUTHENTICATED,
    width: int = 0,
    height: int = 0,
    fps: int = 0,
    duration_ms: int = 0,
    codec: str = "",
) -> AssetItemModel: ...
```

`AssetTitleService` に role-aware title resolver を追加する。

```python
class AssetTitleService:
    @staticmethod
    def resolve_role_title(
        *,
        provided_title: str | None,
        parent_title: str | None,
        role_label: str | None,
        asset_label: str,
        general_role_labels: set[str] | None = None,
    ) -> str: ...
```

## 実装計画
1. #131 の完了内容と現行 `AssetCreateService` / `SyncAssetIngestionService` を前提に、重複しない API だけを設計する。
2. image については既存 `SyncAssetIngestionService.create_or_link_image_from_bytes(...)` を public API として足りるか確認し、不足分だけ wrapper を追加する。
3. video については `VideoStrategy` / `AssetCreateService.create_file_backed_asset(...)` と同じ identity / validation / cleanup policy に寄せる。
4. soft-deleted identity は既存方針どおり `DuplicateResourceError` として扱う。
5. `source` は caller required とし、`meta_extra` は `AssetItemModel.meta` にそのまま反映する。
6. `AssetTitleService.resolve_role_title(...)` を追加し、provided title、parent title、general role label、空値 fallback を unit test で固定する。
7. assets guide / usage に consumer project 向け helper と責務分界を追記する。

## 完了基準
- [x] YouTube / Link の既存 create-or-get API と重複していない
- [x] uploaded image / video の create-or-link helper が public API として利用できる
- [x] file identity、soft-deleted duplicate、upload cleanup、visibility、source、meta_extra の contract がテストされている
- [x] role-aware title resolver が `AssetTitleService` に追加されている
- [x] mine-py の `ani_video` asset create helper を削減できる API になっている

## 実装結果
- `AssetCreateService.get_or_create_uploaded_image_asset(...)` を追加した。
- `AssetCreateService.get_or_create_uploaded_video_asset(...)` を追加した。
- `AssetTitleService.resolve_role_title(...)` を追加した。
- `tests/integration_tests/assets/test_asset_create_or_get_service.py` に uploaded image/video helper の coverage を追加した。
- `tests/unit_tests/assets/test_asset_title_service.py` に role title resolver の coverage を追加した。

## 関連ドキュメント
- `docs/guides/assets/README.md`
- `docs/guides/assets/api_and_lifecycle.md`
- `docs/guides/assets/upload_field_resolution.md`
- `docs/guides/testing/README.md`
- `docs/guides/testing/assets_testing.md`
- `docs/issues/completed/131_asset_create_or_get_helpers_for_youtube_and_link.md`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/docs/proposals/050_fast_domain_asset_create_followups.md`
