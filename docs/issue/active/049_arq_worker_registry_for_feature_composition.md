# Issue #049: Arq worker registry / builder と invoke cron 統合

## ステータス

- 作成日: 2026-03-29
- 優先度: 中
- 複雑度: 中
- 状態: Active
- 最終更新: 2026-03-29

## 背景

従来の Arq worker は固定の `WorkerSettings` に job / cron を直接書いており、
feature 合成や consumer project 側の拡張に向いていなかった。

また、invoke は `@task` で宣言できる一方、Arq は別の導線だったため、
特に「定期実行したい task」を同じ定義スタイルで扱いにくかった。

この issue では、まず Arq 側に registry / builder を導入し、
その上で invoke `@task(..., arq_cron=...)` を cron に載せる流れまでを扱う。

## 目的

- Arq 定義を `register_arq(registry)` に集約できるようにする
- worker の正準導線を builder entrypoint に寄せる
- feature と consumer project の両方で `arq_defs.py` を追加すれば worker に参加できるようにする
- invoke task については cron のみ統合し、`@task(..., arq_cron=...)` から登録できるようにする

## 決定事項

- Arq 定義 module 名は `arq_defs`
- 正準インターフェースは `register_arq(registry)`
- registry API は最小構成

```python
registry.job(func, *, name=None, timeout=None, max_tries=None)
registry.cron(func, *, name=None, hour=None, minute=None, timeout=None, max_tries=None)
```

- job 名の既定は関数名
- 重複 job 名は fail-fast
- 正準 worker module は builder entrypoint
  - `fast_domain.arq.worker.WorkerSettings`
- invoke と統合するのは cron のみ
  - job 全般は統合対象にしない

## 実装フェーズ

### Phase 1: registry / builder の土台

- [x] `register_arq(registry)` を正準化
- [x] `registry.job()` / `registry.cron()` の最小 API を定義
- [x] job 名の既定を関数名に固定
- [x] 重複を fail-fast にする
- [x] discovery module 名を `arq_defs` に固定

### Phase 2: worker entrypoint の再構成

- [x] `worker_registry` を実装
- [x] `worker_builder` を実装
- [x] builder entrypoint `fast_domain.arq.worker.WorkerSettings` を追加
- [x] assets の Arq 定義を `arq_defs.py` へ移行
- [x] 旧 `arq_worker.py` 互換レイヤを削除

### Phase 3: discovery と guide

- [x] `config.get_arq_definition_packages()` を追加
- [x] `task_packages + ".arq_defs"` で discovery できるようにした
- [x] `worker_module` の default を builder entrypoint に寄せた
- [x] Arq guide / `arq_defs` guide を更新

### Phase 4: invoke task cron metadata

- [x] `@task(..., arq_cron=...)` を追加
- [x] task object に `arq_cron` metadata を保持
- [x] metadata の最小 schema を定義
- [x] metadata 周りの unit test を追加

### Phase 5: invoke -> Arq cron bridge

- [x] `execute_task_object(...)` を追加して invoke task 実行を共通化
- [x] `create_invoke_cron_task(...)` を実装
- [x] `register_invoke_task_crons(...)` を実装
- [x] `fast_domain.tasks.arq_defs` から built-in invoke task cron を登録できるようにした
- [x] bridge の unit test を追加
- [ ] invoke task cron の integration test を追加

## 現在の使い方

### 通常の Arq 定義

```python
async def verify_job(ctx):
    ...


def register_arq(registry):
    registry.job(verify_job)
```

### invoke task cron の定義

```python
from fast_domain.invoke import task


@task(track=True, arq_cron={"hour": 3, "minute": 0})
def nightly_cleanup(c):
    print("cleanup")
```

### invoke task cron の登録

```python
from fast_domain.arq.invoke_bridge import register_invoke_task_crons


def register_arq(registry):
    register_invoke_task_crons(registry, package_names=["my_project.tasks"])
```

## 残課題

- invoke task cron の integration test
- consumer project 側の end-to-end サンプル強化
- 実行元別 logging / source 表現の整理
- 必要なら `arq_cron` の schema 拡張

## 完了基準

- [x] feature / consumer project が `arq_defs.py` で Arq 定義を追加できる
- [x] worker の正準導線が builder entrypoint に統一されている
- [x] assets の built-in job / cron が registry / builder に移行済み
- [x] cron を invoke `@task` から登録できる
- [ ] invoke task cron の integration test まで揃っている

## 関連ガイド

- [Arq Guide](../../guides/arq/README.md)
- [Arq Integration](../../guides/arq/arq_integration.md)
- [Arq Registry / `arq_defs` Guide](../../guides/arq/arq_registry_and_defs.md)
- [Invoke Guide](../../guides/invoke/README.md)
- [Invoke Loader Guide](../../guides/invoke/loader.md)

## 関連 Issue

- [028_invoke_arq_integration.md](./028_invoke_arq_integration.md)
- [029_create_invoke_task_for_arq_bridge.md](./029_create_invoke_task_for_arq_bridge.md)
