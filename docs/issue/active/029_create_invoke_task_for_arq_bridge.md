# Issue #029: Invoke task から Arq cron へ橋渡しする bridge

## ステータス

- 作成日: 2026-03-17
- 優先度: 中
- 複雑度: 中
- 状態: Active
- 最終更新: 2026-03-29

## 背景

invoke task と Arq を統合したいが、job 全般を task に寄せると
引数や `enqueue_job()` の責務まで混ざって複雑になる。

一方で cron は、引数なしの定期実行という性質上、
invoke task と統合しやすい。

このため、まずは `@task(..., arq_cron=...)` で定義した invoke task を
Arq cron に載せる bridge を実装対象にする。

## 目的

- invoke task に `arq_cron` metadata を持たせる
- その task を Arq 用 async wrapper に変換する
- `register_arq(registry)` から `registry.cron(...)` へ登録できるようにする
- TaskLog / stdout / stderr / error の扱いを既存 invoke service と揃える

## 今回の実装範囲

### 完了

- [x] `@task(..., arq_cron=...)` を追加
- [x] `arq_cron` の最小 schema を定義
  - `name`
  - `hour`
  - `minute`
  - `timeout`
  - `max_tries`
- [x] invoke task object に `arq_cron` metadata を保持
- [x] `execute_task_object(...)` を追加して invoke task 実行を共通化
- [x] `create_invoke_cron_task(...)` を実装
- [x] `register_invoke_task_crons(...)` を実装
- [x] bridge の unit test を追加

### 未完了

- [ ] 実行元別の logging / source 表現を厳密に整理する
- [ ] invoke task cron の integration test を追加する
- [ ] 必要なら task 引数付き cron の扱いを別 issue で整理する

## 実装方針

### task 側

```python
from fast_domain.invoke import task


@task(track=True, arq_cron={"hour": 3, "minute": 0})
def nightly_cleanup(c):
    print("cleanup")
```

### bridge 側

```python
from fast_domain.arq.invoke_bridge import register_invoke_task_crons


def register_arq(registry):
    register_invoke_task_crons(registry, package_names=["my_project.tasks"])
```

### 実行の流れ

1. invoke task loader で task package を列挙する
2. `arq_cron` metadata を持つ task だけを抽出する
3. `create_invoke_cron_task()` で Arq 用 async wrapper に変換する
4. wrapper を `registry.cron(...)` に登録する
5. 実行時は `execute_task_object(...)` を通して stdout/stderr と TaskLog を扱う

## 完了基準

- [x] cron 向け invoke-Arq bridge の最小仕様が文書化されている
- [x] 最小実装が unit test で検証されている
- [x] `@task(..., arq_cron=...)` を worker 登録へ接続できる
- [ ] cron 実行シナリオの integration test がある

## 関連 Issue

- [028_invoke_arq_integration.md](./028_invoke_arq_integration.md)
- [049_arq_worker_registry_for_feature_composition.md](./049_arq_worker_registry_for_feature_composition.md)
