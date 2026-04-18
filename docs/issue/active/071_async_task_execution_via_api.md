# Issue 071: API 経由のタスク非同期実行とステータス通知

## 概要

現在 `POST /tasks/{task_name}/run` はタスクを **同期的に実行** し、完了するまで HTTP レスポンスを返さない。
長時間タスクでは HTTP タイムアウトやクライアント側の UX 劣化が発生する。

タスクをワーカー(arq)に委譲し、クライアントがジョブの実行状況を取得できる仕組みを導入したい。

## 現状の問題点

### 1. 同期ブロッキング実行

- `execute_task_object()` は `task.body(context, **kwargs)` を **同期的に** 呼び出す
- HTTP レスポンスはタスク完了まで返らない
- 長時間タスクではリバースプロキシや LB のタイムアウトに引っかかる

### 2. 実行状況のリアルタイム取得ができない

- `TaskLog` に `is_running` フラグはあるが、進捗率やログのストリーミングはない
- クライアントはタスク完了まで状態を知る手段がない

### 3. TaskLog モデルの不足

- 明示的な `status` フィールドがない（`is_running` + `error_type` の組み合わせで推測する必要がある）
- ステータスが OpenAPI スキーマに載らず、クライアント側で型安全に扱えない
- `started_at` / `finished_at` / `duration` がない
- `arq_job_id` がなく、arq ジョブとの紐付けができない

### 4. invoke-arq 統合が cron 限定

- `invoke_bridge.py` は cron 登録のみ対応
- API からのオンデマンド実行を arq job として enqueue する仕組みがない
- ただし `create_invoke_cron_task()` のパターン（`asyncio.to_thread` で同期 task を wrap）は再利用可能

## 設計案

### Phase 1: arq job としての非同期タスク実行

#### API 変更

```
POST /tasks/{task_name}/run
```

レスポンスを即座に返し、バックグラウンドで実行する:

```json
{
  "task_log_id": 456,
  "arq_job_id": "abc-123-def",
  "status": "queued"
}
```

#### 実行フロー

1. `POST /tasks/{task_name}/run` を受ける
2. `TaskLog` を `status=queued` で作成する
3. `get_redis_pool()` 経由で arq job を enqueue する
4. `task_log_id` と `arq_job_id` を即座に返す
5. arq worker が job を pickup し、`execute_task_object()` を実行する
6. worker が `TaskLog` を `running` → `success` / `error` に更新する

#### invoke bridge の拡張

`invoke_bridge.py` に `create_invoke_job_task()` を追加し、
cron 用の `create_invoke_cron_task()` と同様のパターンでオンデマンド job を登録する。

### Phase 2: ステータス通知

#### 方式比較

| 方式 | メリット | デメリット |
|---|---|---|
| **ポーリング** | 実装がシンプル、既存の `GET /tasks/logs/{id}` で対応可能 | リアルタイム性が低い、不要なリクエスト |
| **SSE (Server-Sent Events)** | サーバープッシュ、HTTP/1.1 互換、実装が比較的容易 | 単方向のみ、コネクション保持 |
| **WebSocket** | 双方向通信、リアルタイム性が高い | 実装コスト高、FastAPI 側の管理が必要 |

#### 推奨: ポーリング + SSE の段階的導入

**Step 1 — ポーリング（最小コスト）**

- 既存の `GET /tasks/logs/{log_id}` を活用
- `TaskLog` に `status` フィールドを追加（`TaskStatus` enum）
- enum を OpenAPI スキーマに公開し、クライアント側で型安全にステータスを扱えるようにする
- クライアントは `task_log_id` で定期的に状態を確認する
- 追加の依存なしで実装可能

**Step 2 — SSE（オプション）**

- `GET /tasks/{task_log_id}/stream` で SSE エンドポイントを提供
- タスク実行中のログ出力をリアルタイムでストリーミング
- Redis pub/sub または arq の job result polling を利用
- 必要になった段階で追加すればよい

### Phase 3: TaskLog モデル拡張

#### TaskStatus enum

```python
from enum import Enum


class TaskStatus(str, Enum):
    queued = "queued"
    running = "running"
    success = "success"
    error = "error"
```

- `str, Enum` 継承で OpenAPI スキーマに自動的に列挙値が載る
- Pydantic schema / FastAPI レスポンスモデルで使用すればクライアントコード生成にも反映される

#### TaskLog モデル

```python
class TaskLog(BaseModelAuto):
    task_name: str
    status: TaskStatus   # enum で管理
    error_type: str
    message: str
    option_json: dict
    pid: int
    arq_job_id: str      # arq job との紐付け
    started_at: datetime  # 実行開始時刻
    finished_at: datetime # 実行完了時刻

    @property
    def is_running(self) -> bool:
        return self.status == TaskStatus.running
```

- `is_running` は DB カラムを廃止し、`status == running` の computed property にする
- migration で `status`, `arq_job_id`, `started_at`, `finished_at` を追加し、`is_running` カラムを削除する
- レスポンススキーマでも `TaskStatus` を使い、OpenAPI に enum 定義を公開する

## 既存資産の再利用ポイント

| 既存の仕組み | 再利用方法 |
|---|---|
| `invoke_bridge.create_invoke_cron_task()` | 同じパターンで on-demand job 版を作る |
| `WorkerRegistry.job()` | invoke task の arq job 登録に使う |
| `get_redis_pool()` + `enqueue_job()` | API handler から job を enqueue する |
| `execute_task_object()` | worker 内での実際のタスク実行に使う |
| `TaskLogManager` | job 実行前後の TaskLog 更新に使う |
| `GET /tasks/logs/{log_id}` | ポーリングエンドポイントとしてそのまま使える |

## 実装順序の提案

1. **TaskLog モデル拡張** — `status`, `arq_job_id`, `started_at`, `finished_at` を追加
2. **invoke bridge にオンデマンド job 登録を追加** — `create_invoke_job_task()` の実装
3. **`POST /tasks/{task_name}/run` を非同期化** — enqueue して即座にレスポンスを返す
4. **ポーリング対応** — `GET /tasks/logs/{log_id}` のレスポンスに `status` を含める
5. **(任意) SSE エンドポイント追加** — リアルタイム通知が必要になった場合

## 互換性への配慮

- 同期実行モードを併存する（`?mode=sync` パラメータで切り替え）
- `is_running` カラムを削除し computed property へ移行する（レスポンス上は `is_running` を維持）
- TaskLog API（`GET /tasks/logs`）は `status` フィールドの追加のみで破壊的変更なし

## 前提条件

- arq feature が有効であれば非同期実行（`config.arq.enable = True`）
- arq が無効な環境では従来の同期実行にフォールバックする

## 重複実行チェック

- 非同期化後は `TaskLog` の `status` が `queued` または `running` のレコードがあるかで判定する
- 既存の `check_duplicate` の延長として実装する
- `is_running` + `psutil` ベースの既存チェックは `status` ベースに置き換える

## 関連資料

- [Invoke Guide](../../guides/invoke/README.md)
- [Invoke API](../../guides/invoke/api.md)
- [Tracked Task](../../guides/invoke/tracked_task.md)
- [Arq Integration](../../guides/arq/arq_integration.md)
- [Arq Registry / arq_defs Guide](../../guides/arq/arq_registry_and_defs.md)

---

**作成日:** 2026-04-18
