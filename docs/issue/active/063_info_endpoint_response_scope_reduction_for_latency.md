# Issue #063: /info の応答項目見直しによる遅延削減

## ステータス

- 作成日: 2026-04-10
- 優先度: 高
- 複雑度: 中
- 状態: Active

## 問題説明

`GET /info` が環境によって高遅延になり、dashboard 初期表示のボトルネックになっている。

現行実装では、response 項目を返すために以下の重処理が発生し得る。

1. assets filesystem 集計

- `assets.filesystem_size_bytes`
- `assets.filesystem_size_text`
- `assets.filesystem_file_count`

これら 3 項目の算出のために、`Path.rglob("*") + stat()` で upload 配下を全走査している。

2. （PostgreSQL 時）DB サイズ集計

- `database.size_bytes`
- `database.size_text`

`include_database_size=true` で `SELECT pg_database_size(current_database())` を実行する。

## 現状調査（2026-04-10）

コード確認:

- `src/fast_domain/info/api/routes.py`
  - `include_assets_fs: bool = True` が既定値。
  - `include_database_size: bool = False` が既定値。
- `src/fast_domain/info/service.py`
  - `include_assets_fs=true` だと directory 全走査を実行。
  - filesystem 集計は 60 秒キャッシュされるが、初回アクセスはフルスキャン。

ローカル計測（開発環境）:

- `collect_runtime_info(include_assets_fs=False)` は約 0.3-0.6ms。
- `collect_runtime_info(include_assets_fs=True)` 初回は約 4.0ms（2 回目以降はキャッシュで約 0.3ms）。
- `_collect_directory_stats` の単体計測はファイル数にほぼ線形。
  - 1,000 files: 約 77ms
  - 5,000 files: 約 316ms
  - 10,000 files: 約 657ms

上記から、assets filesystem 項目はデータ量依存で遅延が伸びる支配要因になりやすい。

## 想定される問題点

1. dashboard 既定アクセスが `include_assets_fs=true` のため、不要な全走査が初回表示に混入する。
2. `filesystem_*` 3 項目は「容量監視」の用途が中心で、通常の「稼働状態確認」には過剰。
3. 走査中に I/O 負荷が上がると、他 endpoint の応答悪化を誘発する可能性がある。

## 削減候補（優先順）

1. `/info` の既定応答から assets filesystem 系 3 項目を外す

- 削除候補:
  - `assets.filesystem_size_bytes`
  - `assets.filesystem_size_text`
  - `assets.filesystem_file_count`
- 代替:
  - 詳細確認専用 query（例: `include_assets_fs=true`）または別 endpoint に分離

2. `include_assets_fs` の既定値を `false` に変更

- 重処理を opt-in 化して dashboard 初期表示を軽量化する。

3. `/info` の用途を「ヘルス確認」と「容量監視」で分割

- `GET /info` は軽量メタ情報のみ。
- 容量系は `GET /info/storage` などに分離し、明示呼び出し時のみ計算。

## 期待される改善

- 初回アクセスのレイテンシを、assets ファイル数に依存しない形へ近づけられる。
- 大量ファイル環境での worst latency を抑制し、並列アクセス時の巻き込み悪化を減らせる。

## 実装計画

1. API 利用箇所（dashboard/運用スクリプト）で `filesystem_*` 項目の参照有無を確認する。
2. 参照が不要なら response schema から削除し、必要なら別 endpoint に移す。
3. `include_assets_fs` 既定値を `false` に変更し、必要クライアントのみ opt-in 呼び出しへ更新する。
4. integration test / unit test / guide を新仕様に合わせて更新する。

## 完了基準

1. `GET /info` 既定呼び出しで filesystem 全走査が走らない。
2. dashboard 既定アクセスで `/info` の遅延が安定して低下する。
3. 容量監視用途は明示的な経路で継続利用できる。

## 関連ファイル

- `src/fast_domain/info/api/routes.py`
- `src/fast_domain/info/service.py`
- `src/fast_domain/info/schemas.py`
- `tests/integration_tests/test_info_routes.py`
- `docs/guides/info/README.md`
- `docs/issue/completed/062_info_endpoint_phase_deep_dive_and_lightweight_response.md`
