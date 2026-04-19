# Issue #062: /info の phase 深掘りと軽量レスポンス最適化

## ステータス

- 作成日: 2026-04-07
- 完了日: 2026-04-07
- 優先度: 高
- 複雑度: 高
- 状態: Completed

## 背景

Issue #061 の対応後に `/info` 遅延が継続したため、フォローアップとして調査を開始した。

その後、asset 表示要件を「ディスク圧迫確認用の 1 指標（Filesystem Total）のみ」に見直し、assets logical 集計（DB 4 クエリ）は削除済み。

観測上は、single 実行で `/info` のみ高遅延、parallel 実行で他 endpoint も同時に 6-7 秒帯へ悪化しており、`/info` の重処理が共有ボトルネック化している可能性が高い。

## 本 issue の完了スコープ

「dashboard 初期表示で不要な重処理を削る」ことを目的に、以下を実施して完了とする。

1. assets サイズ情報の簡素化

- asset 表示要件を 1 指標（Filesystem Total）へ統一。
- logical/active/deleted/by_type の集計と返却を削除。

2. `/info` の DB サイズ取得を軽量化

- `include_database_size` query を追加。
- 既定値を `false` とし、重い `pg_database_size` の実行を既定経路で回避。

3. テスト更新

- `/info` の新レスポンス仕様に合わせて integration/unit テストを更新。
- `include_database_size=false` で DB サイズ取得クエリを呼ばないことを unit で検証。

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

## 受け入れ条件

1. `/info` の assets サイズ情報が 1 指標に整理されている。
2. 既定経路で DB サイズ取得の重処理が回避される。
3. 既存テストが新仕様で通過する。

## テスト方針

Unit Test:

- `include_database_size=false` で DB サイズ取得クエリが呼ばれないこと。

Integration Test:

- `/info` レスポンスが新仕様（filesystem 指標中心）に一致すること。

## 関連箇所

- `src/fast_domain/info/api/routes.py`
- `src/fast_domain/info/service.py`
- `src/fast_domain/logging.py`
- `docs/guides/info/README.md`
- `docs/guides/logging_guide.md`

## 備考

- 本 issue で見送った「request 相関キー付き phase 詳細化」「共有待ち可視化」は、共通インターフェース設計を含むため別 issue で扱う。
