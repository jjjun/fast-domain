# Issue #062: /info の phase 深掘りと軽量レスポンス最適化

## ステータス

- 作成日: 2026-04-07
- 優先度: 高
- 複雑度: 高
- 状態: Active

## 背景

Issue #061 の対応後に `/info` 遅延が継続したため、フォローアップとして調査を開始した。

その後、asset 表示要件を「ディスク圧迫確認用の 1 指標（Filesystem Total）のみ」に見直し、assets logical 集計（DB 4 クエリ）は削除済み。

観測上は、single 実行で `/info` のみ高遅延、parallel 実行で他 endpoint も同時に 6-7 秒帯へ悪化しており、`/info` の重処理が共有ボトルネック化している可能性が高い。

## 受領した再計測サマリ（project 側）

代表値:

- single `/info?include_assets_fs=false`: p50 約 7.1s, p95 約 13.8s
- single `/tasks?include_running=false`: p50 約 10ms
- single `/tasks/logs?...&include_count=false`: p50 約 32ms
- single `/auth/admin/users`: p50 約 30ms
- parallel では 4 endpoint が同時に約 6.8-7.4s へ収束

この分布から、`/info` の一部 phase が支配的で、並列時に共有資源（DB 接続・セッション待ち等）へ波及している疑いがある。

## 現状実装の確認結果（fast-domain 側）

### 1. assets は filesystem 指標のみに簡素化済み

- `/info` の asset サイズは filesystem 集計のみ。
- logical/active/deleted/by_type の DB 集計は削除済み。

### 2. それでも `/info` 全体遅延は残る可能性がある

- DB 情報として `pg_database_size(current_database())` を毎回取得する経路があり、環境によっては高コストになり得る。
- phase ログはあるが request 相関キーがなく、並列時の個別追跡が難しい。

### 3. 並列劣化時の共有待ち計測が未整備

- DB checkout wait や queueing time の計測がないため、`/info` 実行中に他 endpoint が待たされる根因をログで説明しづらい。

## 問題定義

- assets は軽量化済みだが、`/info` の残遅延要因（database phase 等）を切り分ける観測性が不足している。
- phase 粒度と request 相関が不足し、7-14 秒級遅延の実支配 phase をログだけで確定しにくい。
- 並列時の全 endpoint 劣化について、DB 接続待ちなどの共有待ち時間が可視化されていない。

## 実装要求（フォローアップ）

### A. `/info` phase ログの深掘り（継続）

1. request 相関キーを追加

- `request_id` または `trace_id` を `/info` phase ログに出力する。

2. database phase の内訳を追加

- `database_size_query`
- 必要に応じて `database_connect` など

3. 追加属性

- `include_assets_fs`
- 各 phase の `elapsed_ms`

### B. `/info` の追加軽量モード

候補 1:

- `include_database_size=false` を追加し、`pg_database_size` 取得を省略可能にする。

候補 2:

- `fields` 指定で最小レスポンス（app + database など）を選択可能にする。

優先案は候補 1（差分が小さく、dashboard 初期表示で効きやすい）。

### C. database 情報取得の最適化

- `pg_database_size` の実行コストを実測し、必要なら短 TTL cache を導入する。
- DB backend ごとに「初期表示で必要な情報」の最小セットを定義する。

### D. 並列時の共有待ち可視化

- DB checkout wait time の計測ポイントを導入する。
- request 単位で queueing/busy 時間を観測可能にする。

## 実装方針（提案）

### Phase 1: 観測性強化（先行）

- `/info` phase を細分化して structured log を追加。
- request 相関キーと query フラグを必ず出力。
- まず「どの phase が遅いか」を再現可能にする。

### Phase 2: 軽量レスポンス導線

- `include_database_size` を導入し、dashboard 初期表示の既定経路で重い DB サイズ取得を外せるようにする。
- 互換性維持のため既定値は `true`。

### Phase 3: 集計最適化

- database size 取得のコストと cache 戦略を比較し、採用案を決定。

### Phase 4: 並列劣化の根因特定

- DB 待ち時間計測を導入して、`/info` 実行時の他 endpoint 波及を定量化。
- 必要なら接続プール設定やクエリ実行方針を次 issue に分離。

## 受け入れ条件

1. `/info` のサブ phase 遅延がログで定量化できる。
2. 軽量モード適用時に `/info` single p95 が現状比で有意改善する。
3. parallel 実行時の全 endpoint 同時劣化が緩和する、または根因がログで説明可能になる。

## テスト方針

Unit Test:

- `include_database_size=false` で DB サイズ取得クエリが呼ばれないこと。
- phase ログに required key（endpoint/phase/elapsed_ms/request_id/query flags）が含まれること。

Integration Test:

- `/info?include_assets_fs=false&include_database_size=false` のレスポンス互換。
- 既存 `/tasks`, `/tasks/logs`, `/auth/admin/users` に退行がないこと。

## 関連箇所

- `src/fast_domain/info/api/routes.py`
- `src/fast_domain/info/service.py`
- `src/fast_domain/logging.py`
- `docs/guides/info/README.md`
- `docs/guides/logging_guide.md`

## 備考

- 本 issue は、Issue #061 の「phase 可視化と軽量化」を `/info` の残課題に対して拡張する follow-up とする。
- dashboard 側の初期表示要件に合わせ、重い集計は opt-in 化または遅延ロード前提で設計する。
