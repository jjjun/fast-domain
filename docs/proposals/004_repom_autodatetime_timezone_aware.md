# Proposal #004: AutoDateTime のタイムゾーン対応

## Metadata

| Item | Value |
|------|---|
| ID | 004 |
| Target package | `repom` |
| Type | `bugfix` |
| Status | `draft` |
| Created | 2026-04-22 |
| Updated | 2026-04-22 |

---

## Summary

repom の `AutoDateTime` カスタム型は `impl = DateTime`（`TIMESTAMP WITHOUT TIME ZONE`）を使っており、
`created_at` / `updated_at` の値が常に naive datetime として DB に保存される。
その結果、fast-domain / mine-py の全モデルの `created_at` / `updated_at` が API レスポンスでタイムゾーンなし文字列として返る。

この proposal では `AutoDateTime` を `TIMESTAMP WITH TIME ZONE` ベースに変更し、
既存の naive datetime が渡された場合でも UTC として安全に扱えるよう `process_bind_param` / `process_result_value` を修正することを提案する。

fast-domain・mine-py いずれも全モデルの `created_at` / `updated_at` を `AutoDateTime` に依存しているため、
repom 側の修正が先行して行われることで downstream 側の変更なしに問題が解消される。

---

## Background

mine-py の API レスポンスで返される日時文字列にタイムゾーン情報が含まれない問題が発見された（mine-py Issue #115）。

```
"created_at": "2026-04-22T10:30:00"    ❌ naive（タイムゾーン不明）
"created_at": "2026-04-22T10:30:00+00:00"  ✓ UTC 明示
```

`created_at` / `updated_at` は全モデルが継承する `BaseModelAuto` で `AutoDateTime` を使って定義されている。
mine-py 側だけで対処しようとしても `AutoDateTime` を変更できないため、repom 側の修正が先に必要になる。

---

## Current state and problem

### Current state

`repom/repom/custom_types/AutoDateTime.py` の現状:

```python
from sqlalchemy.types import TypeDecorator, DateTime
from datetime import datetime

class AutoDateTime(TypeDecorator):
    impl = DateTime        # TIMESTAMP WITHOUT TIME ZONE
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            value = datetime.now()  # naive datetime（システムローカル）
        return value

    def process_result_value(self, value, dialect):
        return value          # tzinfo を付与しない
```

### Problem

1. **`impl = DateTime`** は `TIMESTAMP WITHOUT TIME ZONE` として DDL が生成される。timezone-aware な値を渡しても DB 保存時にタイムゾーン情報が除去される。
2. **`datetime.now()`** はシステムローカル時刻の naive datetime を生成する。UTC 前提のサーバーでは `datetime.now(timezone.utc)` が正しい。
3. **`process_result_value`** が DB から読んだ naive datetime をそのまま返すため、Pydantic シリアライズ時にタイムゾーンなし文字列になる。
4. `AutoDateTime` は fast-domain / mine-py の全モデルの `created_at` / `updated_at` に使われており、影響範囲が最も広い。

---

## Proposed change

### Proposal

```python
from sqlalchemy.types import TypeDecorator, DateTime
from datetime import datetime, timezone


class AutoDateTime(TypeDecorator):
    impl = DateTime(timezone=True)  # TIMESTAMP WITH TIME ZONE に変更
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            value = datetime.now(timezone.utc)  # UTC aware に変更
        # 移行期の安全ネット: naive datetime は UTC として解釈する
        if isinstance(value, datetime) and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value

    def process_result_value(self, value, dialect):
        # DB から返った naive datetime を UTC として補完する
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value
```

**変更ポイントの意図:**

- `impl = DateTime(timezone=True)`: DDL を `TIMESTAMP WITH TIME ZONE` にする
- `datetime.now(timezone.utc)`: デフォルト値を UTC aware にする
- `process_bind_param` の naive 補完: 既存コードが `datetime.now()` を渡してきた場合の互換性を維持する
- `process_result_value` の naive 補完: 既存データ（`TIMESTAMP WITHOUT TIME ZONE` で保存済み）を読み出したときに UTC として扱う（サーバーは UTC 動作前提）

### Non-goals

- `AutoDateTime` のデフォルト値生成ロジック（`None` 時に自動で now を入れる）の変更は行わない
- `updated_at` の自動更新ロジック（`BaseModel` の SQLAlchemy Event）への変更は行わない
- タイムゾーン変換（UTC 以外へのコンバート）は行わない

---

## Impact

### Impact on repom

- `AutoDateTime` の `impl` が `DateTime` → `DateTime(timezone=True)` に変わるため、**新規テーブル作成時の DDL が変わる**
- repom 自身の Alembic マイグレーション（`dbdcc59b0b68_comment.py` 等）が参照しているカラム型も再確認が必要
- repom のテスト (`test_createdat.py` 等) で naive datetime を期待しているテストがある場合は修正が必要

### Impact on fast-domain

- fast-domain 側のモデル定義変更は不要（`AutoDateTime` を継承しているため自動的に修正される）
- **Alembic マイグレーションが必要**: 既存テーブルの `created_at` / `updated_at` を `TIMESTAMP WITHOUT TIME ZONE` → `TIMESTAMP WITH TIME ZONE` に変更する
- `BaseModel` の `updated_at` 自動更新 Event は変更不要（`datetime.now(timezone.utc)` や aware datetime を渡すようにすることが望ましいが、`process_bind_param` の補完があるため破壊的変更にはならない）

---

## Migration or rollout notes

### DB マイグレーション

`TIMESTAMP WITHOUT TIME ZONE` → `TIMESTAMP WITH TIME ZONE` の変換は PostgreSQL では次のように行う:

```sql
ALTER TABLE <table_name>
ALTER COLUMN created_at TYPE TIMESTAMP WITH TIME ZONE
USING created_at AT TIME ZONE 'UTC';

ALTER TABLE <table_name>
ALTER COLUMN updated_at TYPE TIMESTAMP WITH TIME ZONE
USING updated_at AT TIME ZONE 'UTC';
```

- 既存データは UTC として解釈する（サーバーは UTC 動作前提）
- fast-domain 側と mine-py 側それぞれで全対象テーブルへのマイグレーションが必要
- SQLite を使う開発環境・テスト環境では `DateTime(timezone=True)` のハンドリングが方言依存なので動作確認が必要

### 推奨リリース順序

1. repom 側: `AutoDateTime` 修正 + repom のテスト修正
2. fast-domain 側: repom を更新して動作確認 + Alembic マイグレーション作成
3. mine-py 側: repom / fast-domain を更新して動作確認 + mine-py 固有の `DateTime` カラムへの対応 + Alembic マイグレーション作成

---

## Related files

- `submod/repom/repom/custom_types/AutoDateTime.py`
- `submod/repom/alembic/versions/dbdcc59b0b68_comment.py`
- `submod/repom/tests/unit_tests/custom_types/test_createdat.py`
- `src/fast_domain/invoke/models.py`（`TaskLog.started_at` / `finished_at` は別途 Issue #077 で対応）
- `docs/issues/active/077_datetime_timezone_tasklog_columns.md`

---

## Discussion log

### 2026-04-22 - fast-domain

- 初版作成
- mine-py proposal 004 の内容を fast-domain → repom 向けに再整理
- `AssetItemLinkModel.site_checked_at` / `screenshot_synced_at` は既に `DateTime(timezone=True)` 対応済みのためスコープ外
- `TaskLog.started_at` / `finished_at` は fast-domain Issue #077 で別途対応

---
