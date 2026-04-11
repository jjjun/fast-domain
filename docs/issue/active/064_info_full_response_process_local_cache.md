# Issue #064: /info 全体レスポンスの process-local cache 導入

## ステータス

- 作成日: 2026-04-11
- 優先度: 中
- 複雑度: 中
- 状態: Active

## 問題説明

現在の `GET /info` は、重い項目だけを個別に cache しており、endpoint 全体のレスポンスは毎回組み立て直している。

現状の cache 対象:

- `app.task_log_count`
  - 12 時間 TTL の process-local cache
- `assets.filesystem_*`
  - upload root ごとの 12 時間 TTL の process-local cache

この構成でも高コストな filesystem 走査は抑えられているが、`/info` 全体としては毎回 service を通るため、endpoint 契約を 1 つのまとまりとして安定して返す設計にはなっていない。

また、現在の `GET /info` は query parameter により結果が変わる。

- `include_assets_fs`
- `include_database_size`

そのため `/info` 全体の process-local cache を導入する場合は、query 条件を含めた cache key、TTL、既存個別 cache との責務分離を設計し直す必要がある。

## 目的

`GET /info` のレスポンス全体を process-local cache できる構成に整理し、同一条件の連続呼び出しで service 全体の再計算を避けられるようにする。

## 検討論点

1. cache key

- `include_assets_fs`
- `include_database_size`
- 将来 query が増えた場合の拡張方針

2. TTL と鮮度

- `/info` 全体 cache の TTL をどれくらいにするか
- 既存の `task_log_count` / `assets filesystem` の 12 時間 TTL と整合させるか
- `database` 情報を全体 cache に含めた場合の stale 許容をどう定義するか

3. 既存個別 cache との関係

- 二重 cache を許容するか
- `/info` 全体 cache 導入後も個別 cache を残すか
- 責務を `/info` 全体 cache 側へ寄せるか

4. 観測性

- cache hit / miss をログで判別できるようにするか
- 現在の `filesystem_cache_refresh_at` をどう扱うか
- `/info` 全体 cache の更新予定時刻を返すか

5. テスト方針

- unit test で cache key / TTL / hit / miss を固定する
- integration test で query 条件ごとのレスポンス契約を固定する

## 実装方針案

1. `/info` 全体レスポンス用の process-local cache を service 層に追加する
2. cache key は少なくとも `include_assets_fs` と `include_database_size` を含める
3. cache payload は `RuntimeInfo` 相当の構造とし、hit 時はそのまま返す
4. 既存の個別 cache は初期段階では維持し、先に全体 cache の導入効果と責務の妥当性を確認する
5. その後、二重 cache が過剰であれば整理 issue を別途切る

## 完了基準

1. 同一 query 条件の `GET /info` で全体レスポンス cache が使われる
2. query 条件が異なる場合は別 cache として扱われる
3. 既存機能を壊さずに unit / integration test が通る
4. guide が全体 cache 導入後の仕様に一致する

## 関連ファイル

- `src/fast_domain/info/api/routes.py`
- `src/fast_domain/info/service.py`
- `src/fast_domain/info/schemas.py`
- `tests/unit_tests/test_fast_domain_info.py`
- `tests/integration_tests/test_info_routes.py`
- `docs/guides/info/README.md`
