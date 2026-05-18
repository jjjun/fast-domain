# Issue: multipart asset upload の meta field parser を public helper 化する

## ステータス
- **作成日**: 2026-05-18
- **優先度**: 中
- **複雑度**: 低

## 問題説明
fast-domain の asset upload route には `parse_meta_field()` があるが、現在は `fast_domain.assets.api.routes` 内の route-local helper として閉じている。

mine-py の `ani_video` asset upload route でも同じ validation が重複している。

現行の共通挙動:

- `None` / 空文字は `{}`
- JSON decode に失敗した場合は HTTP 400
- parse 結果が JSON object / dict でない場合は HTTP 400
- error detail は `"meta must be a JSON object string"`

この処理は multipart asset upload の generic validation であり、consumer project の route から public helper として利用できると validation drift を避けられる。

## 期待される動作
fast-domain の asset upload helper として `parse_meta_field()` を public module に移す。

想定する公開先:

- `fast_domain.assets.upload_helpers`

想定する contract:

```python
def parse_meta_field(meta: str | None) -> dict:
    """Parse multipart `meta` payload as a JSON object string."""
```

期待する挙動:

- `None` / `""` は `{}`
- JSON object string は `dict` として返す
- JSON decode error は `HTTPException(status_code=400, detail="meta must be a JSON object string")`
- JSON object 以外も同じ HTTP 400

fast-domain 内の `/assets/audios`, `/assets/videos`, `/assets/images` create route も、この public helper を import して使う。

## 実装計画
1. `docs/guides/assets/README.md` と `docs/guides/testing/assets_testing.md` に照らして、asset upload helper の公開場所を確定する。
2. `src/fast_domain/assets/upload_helpers.py` を追加し、`parse_meta_field()` を移動する。
3. `src/fast_domain/assets/api/routes.py` の route-local helper を削除し、public helper を import する。
4. `tests/unit_tests/assets/` に parser の unit test を追加する。
5. 必要に応じて upload field resolution / assets guide に public helper を追記する。

## 完了基準
- fast-domain と consumer project が同じ `parse_meta_field()` を import できる。
- 既存 `/assets/*` multipart upload の HTTP contract が変わらない。
- invalid JSON / JSON array / scalar / `None` / 空文字の unit test がある。
- `uv run pytest tests/unit_tests/assets tests/integration_tests/assets --no-cov` が通る。

## 関連ドキュメント
- `docs/guides/assets/README.md`
- `docs/guides/assets/upload_field_resolution.md`
- `docs/guides/testing/assets_testing.md`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/docs/proposals/048_fast_domain_asset_meta_field_parser.md`
- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/src/domains/ani_video/api/_asset_route_helpers.py`
- `src/fast_domain/assets/api/routes.py`
