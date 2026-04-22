# Issue: TaskLog の started_at / finished_at にタイムゾーン型を付与する

## ステータス
- **作成日**: 2026-04-22
- **優先度**: 中
- **複雑度**: 低
- **起票元**: mine-py proposal [004_repom_fast_domain_datetime_timezone](../../proposals/004_repom_fast_domain_datetime_timezone.md) ※ mine-py 側の docs/proposals/ に存在

---

## 問題説明

`fast_domain/invoke/models.py` の `TaskLog.started_at` / `finished_at` が `mapped_column()` に
型指定なしで定義されているため、SQLAlchemy のデフォルト型 `DateTime`（plain = `TIMESTAMP WITHOUT TIME ZONE`）が使われている。

```python
# 現状
started_at: Mapped[Optional[datetime]] = mapped_column(
    nullable=True, default=None, info={"description": "実行開始日時"}
)
finished_at: Mapped[Optional[datetime]] = mapped_column(
    nullable=True, default=None, info={"description": "実行完了日時"}
)
```

`TaskLogManager` では `datetime.now(timezone.utc)` を使って UTC aware な値を書き込んでいるが、
カラム型が `TIMESTAMP WITHOUT TIME ZONE` のため、DB 保存・読み出し時にタイムゾーン情報が失われる。
結果として API レスポンスで返る文字列がタイムゾーンなし（naive datetime）になる。

**補足:** `AssetItemLinkModel.site_checked_at` / `screenshot_synced_at` は既に `DateTime(timezone=True)` で定義済みのため対応不要。

---

## 期待される動作

- `started_at` / `finished_at` が `DateTime(timezone=True)` (`TIMESTAMP WITH TIME ZONE`) として定義される
- API レスポンスで `"2026-04-22T10:30:00+00:00"` のようにタイムゾーン付き文字列が返る
- `datetime.now(timezone.utc)` で書き込んだ値が読み出し時にも aware datetime として取り出せる

---

## 関連する upstream 課題

**repom の `AutoDateTime`（`created_at` / `updated_at`）** も同様に naive datetime を返す問題がある。
こちらは repom 側の修正が必要で、fast-domain のスコープ外。
repom 側の対応完了後、fast-domain 全体の `created_at` / `updated_at` が自動的に修正される。

---

## 実装計画

1. `src/fast_domain/invoke/models.py` の `started_at` / `finished_at` に `DateTime(timezone=True)` を追加
2. Alembic マイグレーションを作成
   - `TIMESTAMP WITHOUT TIME ZONE` → `TIMESTAMP WITH TIME ZONE USING started_at AT TIME ZONE 'UTC'`
   - 対象テーブル: `task_log`（実際のテーブル名は確認が必要）
3. マイグレーション適用確認（dev 環境）
4. `TaskLogManager` の書き込み箇所（`datetime.now(timezone.utc)`）が引き続き正常動作することを確認
5. テスト追加またはレスポンス検証

---

## 対象ファイル

- `src/fast_domain/invoke/models.py`（モデル修正）
- `alembic/versions/` 配下に新規マイグレーションファイルを追加
