# Issue: DB 情報収集ロジックを repom 側に共通化する

## ステータス
- **作成日**: 2026-05-17
- **優先度**: 低
- **複雑度**: 中

## 問題説明

DB 情報（backend / target / size / 接続可否）を集める関数群が、fast-domain と repom にほぼ同じロジックで二重に存在する。

### fast-domain 側

[src/fast_domain/info/service.py:182-329](../../../src/fast_domain/info/service.py#L182-L329):

- `format_size(size_bytes)` — バイト数を人が読める形式に整形
- `_resolve_sqlite_db_path(db_url, root_path)` — `sqlite:///` URL からファイルパス解決
- `_collect_database_info_sync()` — sqlite ファイルサイズ計測 / postgres `pg_database_size` 取得
- `_collect_database_info_async()` — 同上 async 版

### repom 側

`repom/scripts/repom_info.py:16-149`:

- `format_size(size_bytes)` — MB 表示版
- `get_db_file_info()` — sqlite のファイルパス・存在・サイズ
- `parse_postgres_url(db_url)` — postgres URL の host/port/database/user パース
- `test_postgres_connection()` — `SELECT 1` 接続テスト
- `test_redis_connection()` — `redis-py` PING 接続テスト

### 問題点

- 両者は出力フォーマット（MB 表示 vs 自動単位、辞書 vs dataclass）が違うだけで、収集ロジック自体は同じ責務。
- sqlite URL のパース、postgres `pg_database_size` の SQL、エラー型変換などが個別に書かれている。
- `repom_info` CLI と `/info` endpoint のいずれかで DB 情報の表示項目を増やしたい場合、両方を別々に直す必要がある。
- 過去の issue [#062 /info の phase 深掘りと軽量レスポンス最適化](../completed/062_info_endpoint_phase_deep_dive_and_lightweight_response.md) で fast-domain 側だけパフォーマンス改善が入っており、ドリフトが進んでいる。

## 期待される動作

repom 側に構造化 DB 情報コレクタを置き、両者から共有する。

### repom 側に追加する API（提案）

```python
# repom/diagnostics/database_info.py
@dataclass
class DatabaseInfo:
    backend: str            # "sqlite" / "postgres" / ...
    target: str             # ファイルパス / database 名 / ":memory:"
    size_bytes: int | None
    size_text: str
    status: str             # "ok" / "unavailable" / "unsupported"
    error: str = ""

def collect_database_info_sync(
    *,
    include_database_size: bool = True,
) -> DatabaseInfo: ...

async def collect_database_info_async(
    session: AsyncSession | None = None,
    *,
    include_database_size: bool = True,
) -> DatabaseInfo: ...

def format_size(size_bytes: int | None, *, unit: str = "auto") -> str: ...
```

### consumer 側

- `repom_info` CLI: `DatabaseInfo` を読み、現行のテキスト整形に流す
- fast-domain `/info`: `DatabaseInfo` を Pydantic schema にマップして返す

## 実装計画

1. repom 側 proposal を起票し、以下を合意:
   - `repom.diagnostics.collect_database_info_sync/async` の公開
   - `DatabaseInfo` dataclass の field 定義（fast-domain と repom_info の両者が必要とする項目を網羅）
   - `format_size` の単位指定オプション（CLI の MB 固定表示 / endpoint の自動単位の両方をカバー）
2. repom 側変更がリリースされた後、fast-domain で:
   - [src/fast_domain/info/service.py:182-329](../../../src/fast_domain/info/service.py#L182-L329) の `_resolve_sqlite_db_path` / `_collect_database_info_sync` / `_collect_database_info_async` を repom API 呼び出しに置換
   - `format_size` も repom 側に統合（fast-domain の自動単位ロジックを repom に移す）
   - キャッシュ層（`_RUNTIME_INFO_CACHE_TTL_SECONDS` 等）は fast-domain 側に残す（HTTP endpoint の関心事）
3. repom 側 `repom_info` の DB 情報表示も `DatabaseInfo` 経由に揃える（次フェーズで OK）
4. テスト:
   - [tests/feature/info](../../../tests/feature/info)（存在すれば）の既存テストが green であることを確認
   - sqlite `:memory:` / sqlite ファイル / postgres 利用可 / postgres 利用不可 の 4 パターンを repom 側 unit test でカバー

## 完了基準

- fast-domain `info/service.py` から sqlite URL パース / postgres `pg_database_size` SQL / `format_size` 重複実装が消えている
- `repom.diagnostics.collect_database_info_sync/async` が public として使える
- `/info` endpoint の response shape が変わっていない（互換性維持）
- `uv run pytest` が green
- runtime E2E (`uv run e2e all` 等で `/info` を呼ぶシナリオがあれば) で問題が出ない

## 関連ドキュメント

- fast-domain: [src/fast_domain/info/service.py](../../../src/fast_domain/info/service.py)
- fast-domain: [docs/guides/info/README.md](../../guides/info/README.md)
- 関連 issue: [#062 /info の phase 深掘りと軽量レスポンス最適化](../completed/062_info_endpoint_phase_deep_dive_and_lightweight_response.md)
- 関連 issue: [#063 /info の応答項目見直しによる遅延削減](../completed/063_info_endpoint_response_scope_reduction_for_latency.md)
- 関連 issue: [#064 /info 全体レスポンスの process-local cache 導入](../completed/064_info_full_response_process_local_cache.md)
- 起票予定 proposal: `docs/proposals/029_repom_share_database_info_collector.md`
