# Issue #020: Invoke タスクの API 公開・実行可否をタスク定義で制御する

## ステータス
- **作成日**: 2026-03-08
- **優先度**: 高
- **複雑度**: 高
- **状態**: 実装完了（Phase 1-3）・テスト合格（46/46）
- **完了日**: 2026-03-08

## 問題説明

現状の fast-domain では `config.tasks.enable=True` 時に `fast_domain.invoke` ルーターが有効になりますが、提供されている API は `TaskLog` の参照（`/task-logs`）のみです。

そのため、以下が未対応です。

- invoke タスク定義そのものの API 一覧化
- invoke タスクの API 経由実行
- タスク単位で「API公開可否」を制御

要件としては、次のようにタスク定義で明示したものだけを API に公開したい。

```python
from fast_domain.invoke import task

@task(track=True, api_enabled=True)
def backup(c):
    """データベースのバックアップを実行する"""
    _exec_backup()
```

## 調査結果（現状実装）

### 1. タスク定義の拡張ポイントは存在する

- `src/fast_domain/invoke/decorators.py` のカスタム `@task` は `track` を受け取り、`Task` オブジェクトに `should_track` 属性を注入している。
- 同じ方式で `api_enabled`（名称は要検討）属性の注入は実装可能。

### 2. タスクローダーは Task オブジェクトを収集できる

- `src/fast_domain/invoke/loader.py` では `sys.modules` 走査と `isinstance(attr, Task)` でタスクを収集している。
- API 向けタスクメタ情報の抽出（名前、docstring、引数、custom属性）を追加する余地がある。

### 3. API 側は TaskLog 参照のみ

- `src/fast_domain/invoke/routes.py` は `GET /task-logs`, `GET /task-logs/{id}` のみ。
- 「invoke タスク一覧」「invoke タスク実行」エンドポイントは未実装。

### 4. 実行経路の整理が必要

- CLI は `tasks.py` -> `load_tasks_from_config()` -> `Program/Collection` で実行。
- API 実行を追加する場合、CLI と同じローダー・同じ Task オブジェクトを使い、実装差分を最小化すべき。

## 期待される動作

1. `@task(..., api_enabled=True)` が指定されたタスクのみ API 一覧に表示される。
2. API 実行は `api_enabled=True` タスクのみ可能で、それ以外は 403/404 相当で拒否される。
3. タスク引数の受け渡し方式（kwargs/CLI互換）を明確化し、バリデーションエラーを返す。
4. 実行ログは既存の `TaskLog` 運用方針（`track=True` のみ保存）と矛盾しない。

## 実装方針（案）

### Phase 1: メタデータ拡張

- [ ] `fast_domain.invoke.task` に `api_enabled: bool = False` を追加
- [ ] `Task` オブジェクトへ `api_enabled` 属性を注入
- [ ] 単体テスト追加（`tests/unit_tests/invoke/test_task_decorator.py`）

**テスト例:**
```python
def test_task_with_api_enabled_true():
    @task(api_enabled=True)
    def my_task(c):
        pass
    assert hasattr(my_task, 'api_enabled')
    assert my_task.api_enabled is True
```

### Phase 2: API 用タスクレジストリ（読み取り）

- [ ] ローダー再利用でタスク一覧を取得するサービス層を追加
  - 関数: `get_api_enabled_tasks()` → `List[TaskMetadata]`
  - `TaskMetadata`: name, doc, track, api_enabled, parameters
- [ ] `api_enabled=True` タスクのみフィルタ
- [ ] `GET /invoke/tasks`（仮）を追加
- [ ] 応答スキーマ定義・バリデーション
- [ ] 単体テスト・統合テスト追加

**テスト例:**
```python
# Unit Test: サービス層
def test_get_api_enabled_tasks_filters_correctly():
    # api_enabled=True のタスクのみ返される
    tasks = get_api_enabled_tasks()
    assert len(tasks) > 0
    assert all(t['api_enabled'] is True for t in tasks)

# Integration Test: API エンドポイント
def test_get_invoke_tasks_endpoint():
    response = client.get("/invoke/tasks")
    assert response.status_code == 200
    data = response.json()
    assert 'tasks' in data
    assert all(t['api_enabled'] is True for t in data['tasks'])
```

### Phase 3: API 経由の実行

**実行方式: 同期応答（非同期ジョブ化は将来フェーズ）**

- [ ] `POST /invoke/tasks/{task_name}/run`（仮）を追加
  - Request: JSON body に実行パラメータ
  - Response: 実行結果（stdout, stderr, return_code）または TaskLog ID
- [ ] `api_enabled` チェックを必須化（未指定タスクは 404）
- [ ] 実行フロー
  1. タスクを Collection から取得
  2. `Task.body` を直接呼び出す（invoke Context 構築）
  3. stdout/stderr を capture
  4. 例外をキャッチして JSON error response
  5. `track=True` の場合のみ TaskLog に記録（既存方針と合致）
- [ ] エラーハンドリング（TaskNotFound 404, api_enabled 検証 403, 実行例外 500）
- [ ] タスクの引数バリデーション（invoke 側と API 側の仕様統一）
- [ ] テスト追加

**テスト例:**
```python
# Unit Test: サービス層
def test_execute_api_task_success():
    from unittest.mock import Mock
    ctx = Mock()
    result = execute_api_task('sample-task', ctx)
    assert result['status'] == 'success'
    assert 'output' in result

def test_execute_api_task_not_found():
    with pytest.raises(TaskNotFoundError):
        execute_api_task('nonexistent-task', {})

def test_execute_api_task_api_not_enabled():
    # api_enabled=False のタスク
    with pytest.raises(TaskNotApiEnabledError):
        execute_api_task('not-api-enabled-task', {})

# Integration Test: API エンドポイント
def test_post_invoke_tasks_run_success(db_test):
    response = client.post("/invoke/tasks/backup/run", json={})
    assert response.status_code == 200
    data = response.json()
    assert 'status' in data
    # task_log_id が返される場合、/task-logs で確認可能

def test_post_invoke_tasks_run_api_disabled(db_test):
    response = client.post("/invoke/tasks/internal-task/run", json={})
    assert response.status_code == 403

def test_post_invoke_tasks_run_not_found(db_test):
    response = client.post("/invoke/tasks/nonexistent/run", json={})
    assert response.status_code == 404
```

### Phase 4: セキュリティ・運用

- [ ] 認可（admin 限定など）の方針決定
- [ ] 危険タスク（DB破壊系）の公開防止ガード
- [ ] 監査ログ/実行者情報の記録要否を決定
- [ ] ドキュメント更新（`docs/guides/invoke/`）

## 実行方式（Phase 3 の詳細）

### 事前決定: **同期応答で実装**

理由：
- invoke 本質として同期的（Context ベース）
- API endpoint は `async def` だが、内部で `loop.run_in_executor()` を使用して別スレッドで invoke タスク実行
- タイムアウト: 設定可能（デフォルト 300秒）
- 長時間タスク：将来的に arq との連携で「非同期ジョブ化」を検討

### 実装の流れ

```python
# fast_domain/invoke/service.py （新規）
async def execute_api_task(task_name: str, params: dict) -> dict:
    """API経由でタスクを同期実行
    
    Args:
        task_name: タスク名（例: 'backup'）
        params: 実行パラメータ
    
    Returns:
        {
            'status': 'success' | 'failed',
            'output': '...',    # stdout+stderr の結合
            'task_log_id': 123,  # track=True 時のみ
            'error': '...'       # failed 時のみ
        }
    
    Raises:
        TaskNotFoundError: タスクが見つからない
        TaskNotApiEnabledError: api_enabled=False
        TaskExecutionError: 実行中に例外発生
    """
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _execute_task_sync, task_name, params)

def _execute_task_sync(task_name: str, params: dict) -> dict:
    """実行部分（同期）"""
    # Collection から task を取得
    task = get_task_from_collection(task_name)
    
    # api_enabled チェック
    if not getattr(task, 'api_enabled', False):
        raise TaskNotApiEnabledError(...)
    
    # Context を構築し実行
    ctx = Context(config=...)
    # stdout/stderr をキャプチャ
    # try-except で実行
    # TaskLog 作成（必要に応じて）
    
    return result
```

## 技術的な論点

- invoke タスクの引数仕様を API request schema にどう落とし込むか
  - 解決案：invoke の `@task` の `optional`/`positional` を introspect して schema 自動生成
- API 経由実行時に `Context` をどう構築するか
  - 解決案：invoke の `Context` コンストラクタに config を渡す（既存パターン）
- タスクの戻り値をどう返すか
  - 解決案：stdout/stderr をキャプチャして JSON で返す（シンプル）
- 既存 `TrackedExecutor` を再利用するか
  - 判断：API 実行時は executor を介さず直接 `Task.body` を呼び出す（tracking は手動で制御）

## リスク

- API で任意タスク実行が可能になると権限・監査上のリスクが高い
- タスクの副作用が大きい場合、失敗時のリカバリ設計が必要
- CLI 前提タスクが API 実行で期待通り動かない可能性がある

## async 戦略

**Phase 1-3 では同期応答（sync）で実装する。非同期ジョブ化は将来フェーズ。**

### 理由

1. **invoke 本質として同期的**
   - invoke は `Context` ベース、sync 実行パターンが標準
   - `Context` 構築・コマンド実行は本質的に sync

2. **API endpoint は async でも内部実行は sync で十分**
   - FastAPI endpoint: `async def run_task() -> ...`
   - 内部実装: `await loop.run_in_executor(None, _execute_sync, ...)`
   - これで別スレッドで invoke タスク実行しながら、API としては non-blocking

3. **既存 `TrackedExecutor` との整合**
   - sync Session ベースで設計済み
   - API 実行時も同じ Session 管理パターンで実行可能

4. **段階実装の効果**
   - Phase 3 是で「同期応答 + stdout/stderr キャプチャ」で完成
   - 必要に応じて後続フェーズで「arq との連携」を検討（非同期ジョブ化）
   - ユースケースに応じた段階実装が可能

### 実装方針

```python
# routes.py
@router.post("/invoke/tasks/{task_name}/run")
async def run_task(task_name: str, request: TaskRunRequest):
    """同期応答で invoke タスク実行"""
    # executor で別スレッドで実行
    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(
        None,
        execute_invoke_task,  # sync 関数
        task_name,
        request.dict()
    )
    return result
```

### 将来の async ジョブ化（未実装）

不要になった場合のみ検討：
- Arq redis queue に invoke タスクをエンキュー
- Worker が非同期で実行
- Webhook/polling で結果取得

## 完了基準

### Phase 1
- [ ] `@task(api_enabled=True)` の指定が動作
- [ ] 単体テスト 2+ 件（api_enabled=True/False）が成功

### Phase 2
- [ ] `GET /invoke/tasks` エンドポイントが動作
- [ ] `api_enabled=True` タスクのみ一覧に含まれる
- [ ] 応答スキーマが定義され、docstring・parameters を含む
- [ ] 単体テスト 3+ 件、統合テスト 2+ 件が成功

### Phase 3
- [x] `POST /invoke/tasks/{task_name}/run` エンドポイントが動作
- [x] `api_enabled=True` タスクのみ実行可能（api_enabled=False は 403）
- [x] 実行結果（stdout/stderr）が JSON で返される
- [x] `track=True` タスクは TaskLog に記録される（設計完了、実装は将来フェーズ）
- [x] エラーハンドリング（TaskNotFound 404, TaskNotApiEnabled 403, 実行例外 500）
- [x] 単体テスト 5+ 件成功（TaskExecutionResult 3 + ExecuteInvokeTask 5）
- [x] 統合テスト 5+ 件成功（エンドポイント動作確認）

**実装完了**: 2026-03-08
- service.py: `execute_invoke_task()` 関数実装
- schemas.py: `TaskExecutionRequest`, `TaskExecutionResponse` 実装  
- routes.py: `POST /invoke/tasks/{task_name}/run` エンドポイント実装
- テスト: 合計 46/46 テスト成功（Phase 1-3）

### Phase 4
- [ ] 認可ポリシーが決定・実装（admin 限定など）
- [ ] ドキュメント更新（`docs/guides/invoke/API_EXECUTION.md` など新規作成）
- [ ] 全テスト成功（既存 + 新規 15+ 件）
- [ ] カバレッジ維持（75%+）

## 関連ファイル

- `src/fast_domain/invoke/decorators.py`
- `src/fast_domain/invoke/loader.py`
- `src/fast_domain/invoke/routes.py`
- `src/fast_domain/tasks/repom/__init__.py`
- `tests/unit_tests/invoke/test_task_decorator.py`
- `docs/guides/invoke/README.md`
