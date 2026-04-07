# Issue #061: dashboard 同時アクセス時の API 遅延改善と phase 計測基盤

## ステータス

- 作成日: 2026-04-07
- 完了日: 2026-04-07
- 優先度: 高
- 複雑度: 高
- 状態: Completed

## 背景

fast-domain 利用プロジェクト（mine-dashboard）にて、初期表示時に以下 endpoint が同時に 12-15 秒帯へ遅延する事象が発生している。

- `/info`
- `/tasks`
- `/tasks/logs?exclude_task_names=cron&offset=0&limit=15`
- `/auth/admin/users`

クライアント計測と proxy 計測が同オーダーで一致しており、API サーバ側の共有ボトルネックが疑われる。

なお、利用プロジェクト側の運用ルールにより `submod/fast-domain/` への直接修正は禁止されているため、本 issue を fast-domain 本体への正式修正依頼として扱う。

## 現状調査（2026-04-07 時点）

### 1. `/info` は filesystem 走査を request thread 上で直接実行している

- `src/fast_domain/info/service.py` の `_collect_directory_stats()` は `Path.rglob()` と `stat()` を同期実行している。
- `collect_runtime_info()` から `_collect_asset_info_async()` が呼ばれ、その中で毎回 `_collect_directory_stats()` が実行される。
- 大量ファイル環境では event loop を長時間占有するリスクがある。

### 2. `/tasks` は毎回 running 判定を計算する

- `src/fast_domain/invoke/service.py` の `get_api_enabled_tasks()` は常に `TaskLogManager.get_running_task_names()` を実行する。
- `get_running_task_names()` は DB 読み取り + psutil プロセス確認を行うため、一覧取得のたびに負荷が増える。

### 3. `/tasks/logs` は list decorator で count を常時有効化している

- `src/fast_domain/invoke/api/routes.py` の `list_task_logs` は `@list_endpoint(TaskLogRepository, include_count=True)`。
- 現行 `list_endpoint` はデコレータ引数の `include_count` 固定で、request query による上書きができない。

### 4. `/auth/admin/users` には遅延分析用の phase 計測ログがない

- `src/fast_domain/auth/api/routes.py` の `admin_list_users` は DB 取得とシリアライズを連続実行している。
- どの phase が支配的かをログから判別できない。

## 実装要求（fast-domain 側）

### A. `/info` の軽量化

1. event loop ブロッキング回避

- `_collect_directory_stats` 実行を thread offload する（例: `asyncio.to_thread(...)`）。

2. filesystem 集計キャッシュ

- upload root ごとに短 TTL（目安 30-120 秒）の process-local cache を導入する。
- 同一時刻帯の多重アクセスで full scan を繰り返さない。

3. 軽量モード query

- `GET /info?include_assets_fs=false` を追加し、filesystem 走査を省略可能にする。
- 既定値は既存互換（`true`）を維持する。

4. phase 計測ログ

- `endpoint=/info` をキーに、最低限以下を記録する。
  - `phase=database|assets_filesystem|assets|total`
  - `elapsed_ms`

### B. `/tasks` の軽量モード

1. running 判定の optional 化

- `GET /tasks?include_running=false` を追加する。
- `false` の場合、running 判定（DB + psutil）を省略する。

2. 互換性

- 既定は `include_running=true` で既存互換を維持する。
- dashboard 側は `false` 指定で利用する想定。

### C. `/tasks/logs` の count optional 化

1. `include_count` query 追加

- `GET /tasks/logs?...&include_count=false` で count クエリを省略する。
- `include_count=true` の場合は従来どおり `total` を返す。

2. list decorator 挙動調整

- endpoint 側 query 指定で `include_count` を上書き可能にする。
- 後方互換のため、既存 endpoint はデコレータ既定値のみでも従来挙動が保たれる設計にする。

### D. `/auth/admin/users` の phase 計測ログ

1. 計測ログ追加

- `endpoint=/auth/admin/users` をキーに、最低限以下を記録する。
  - `phase=db_query|serialize|total`
  - `elapsed_ms`
  - `rows`

## 実装方針（提案）

### Phase 1: API query 拡張

- `/info` に `include_assets_fs: bool = True` を追加。
- `/tasks` に `include_running: bool = True` を追加。
- `/tasks/logs` に `include_count: bool` query を追加し、list endpoint へ反映。

### Phase 2: サービス層の負荷削減

- info filesystem 集計を thread offload 化。
- info filesystem 集計に TTL cache 導入。
- tasks 一覧サービスで running 判定処理を optional 化。

### Phase 3: 計測ログ基盤

- `fast_domain.logging.get_logger(__name__)` を用いた phase ログを追加。
- まずは上記 2 endpoint（`/info`, `/auth/admin/users`）に限定して導入する。
- ログは既存フォーマット互換の key=value 形式を基本とする。

### Phase 4: テストとガイド更新

- query パラメータの既定互換性テストを追加。
- `include_assets_fs=false` / `include_running=false` / `include_count=false` で重処理が呼ばれないことを検証。
- 必要に応じて以下 guide を更新。
  - `docs/guides/info/README.md`
  - `docs/guides/invoke/api.md`
  - `docs/guides/decorators/list_endpoint.md`
  - `docs/guides/auth/README.md`

## 受け入れ条件

- 4 endpoint 同時実行時の `p95` が現状比で有意改善する。
- `/info` が大量ファイル環境で event loop を長時間占有しない。
- dashboard 既定経路で不要な重処理（filesystem full scan / running check / count）が抑制される。
- サーバログのみで遅延 phase を追跡できる。

## 利用プロジェクト側の検証計画（参照）

- ベンチマーク手順: `docs/guides/development/dashboard_api_latency_benchmark_guide.md`
- 比較方法: 単発 10 回 / 4 並列 10 回で p50/p95 比較
- 主対象:
  - `/info?include_assets_fs=false`
  - `/tasks?include_running=false`
  - `/tasks/logs?exclude_task_names=cron&offset=0&limit=15&include_count=false`
  - `/auth/admin/users`

## 関連箇所

- `src/fast_domain/info/api/routes.py`
- `src/fast_domain/info/service.py`
- `src/fast_domain/invoke/api/routes.py`
- `src/fast_domain/invoke/service.py`
- `src/fast_domain/endpoints/list.py`
- `src/fast_domain/auth/api/routes.py`
- `docs/guides/logging_guide.md`

## 補足

- 本 issue は「まず遅延の支配 phase を可視化しつつ、dashboard 経路の重処理を明示的に回避可能にする」ことを第一目的とする。
- 根本的な追加最適化（例: DB インデックス最適化、TaskLog 集約キャッシュ、一覧 API の段階的レスポンス化）は、本 issue 完了後に実測ログを根拠に次 issue として分離する。
