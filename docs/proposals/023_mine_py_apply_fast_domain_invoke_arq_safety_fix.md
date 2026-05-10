# Proposal #023: mine-py apply fast-domain invoke / arq safety fix

## Metadata

| Item | Value |
|------|---|
| ID | 023 |
| Target package | `mine-py` |
| Type | `migration / verification` |
| Status | `proposed` |
| Created | 2026-05-10 |
| Updated | 2026-05-10 |

---

## Summary

fast-domain issue #127 の一部対応として、invoke / arq 周辺の安全性と責務分離が更新された。
`mine-py` 側の source / tests を確認した結果、今回変更された fast-domain の内部 API
（`TaskLogManager`, `enqueue_invoke_task`, `CachedTaskMetadata`, `CronTaskMetadata`,
`TaskLog.option_json["traceback"]` など）へ直接依存する修正箇所は見つからなかった。

ただし `mine-py` は `fast-domain = { path = "./submod/fast-domain", develop = true }`
で fast-domain を submodule 参照している。今回の修正を runtime に反映するには、
`mine-py/submod/fast-domain` の更新と、invoke / arq 利用箇所の回帰確認が必要である。

---

## Background

fast-domain issue #127 の 2026-05-10 対応で、次の変更が入った。

- `/tasks/{task_name}/run` の unexpected `500` response detail を固定文言に変更し、内部例外は server log のみに出す。
- `TaskLogManager.update_error()` が保存 traceback を 8 KiB に truncate し、credential-like value を redact する。
- `TaskLogManager.set_arq_job_id()` を追加し、`enqueue_invoke_task()` の `arq_job_id` 反映を manager 側に集約する。
- arq enqueue 失敗時、作成済み queued TaskLog を error 確定してから例外を再送出する。
- `register_invoke_task_jobs()` の `arq_job` metadata 取得を整理する。

`mine-py` は ARQ / invoke task を広く使っているが、多くは `@task(...)` metadata 宣言であり、
今回の fast-domain 内部実装変更とは互換である。

---

## Current state and problem

### Current state

- `mine-py/pyproject.toml` は `fast-domain` を `./submod/fast-domain` の editable path dependency として参照している。
- `mine-py` source / tests には、今回変更された `TaskLogManager` や `enqueue_invoke_task()` の直接 import は見つからなかった。
- `mine-py` の task metadata は `@task(track=True, api_enabled=True, arq_job=..., arq_cron=...)` 形式で、fast-domain の public decorator contract に乗っている。
- `src/domains/voicescript/services/voice_script_service.py` は `fast_domain.arq.get_redis_pool()` を使って独自 job を enqueue しているが、これは fast-domain の invoke TaskLog lifecycle とは別系統である。
- `src/domains/voicescript/workers/voice_generation_worker.py` は `fast_domain.arq.worker.WorkerSettings` への lazy compatibility proxy を持つ。今回の fast-domain 変更では `WorkerSettings` contract は変わっていない。

### Problem

`mine-py` 側のコード修正は不要だが、submodule を更新しない限り以下の fast-domain 修正は runtime に反映されない。

- `/tasks/{task_name}/run` の internal error detail 非露出化
- TaskLog traceback の redaction / truncation
- invoke async enqueue 失敗時の TaskLog error 確定
- service 層から manager private DB session への依存除去

また、`mine-py` には独自 arq enqueue 実装（voicescript）があるため、fast-domain の invoke enqueue 修正とは別に、
同等の failure lifecycle が必要かは別タスクとして確認する価値がある。

---

## Proposed change

### Proposal

`mine-py` では次を実施する。

- `submod/fast-domain` を fast-domain issue #127 対応後の revision に更新する。
- `poetry lock` / install 状態を必要に応じて更新する。
- invoke / arq に関係する lightweight regression を実行する。
  - task metadata tests
  - arq registration / worker startup tests
  - voicescript enqueue tests
  - API 経由の `/tasks/{task_name}/run` smoke check（可能なら）
- `/tasks/{task_name}/run` で unexpected exception が起きた場合に、response detail が固定文言になることを mine-py runtime でも確認する。
- TaskLog detail を確認できる環境では、保存 traceback が 8 KiB 上限かつ redaction 済みであることを spot check する。

### Non-goals

- `mine-py` の task implementation を変更しない。
- `mine-py` の `@task(..., arq_job=..., arq_cron=...)` metadata 宣言は変更しない。
- fast-domain の `WorkerSettings` lazy build 化（issue #127 PERF-4）は今回未実装のため、この proposal では扱わない。
- voicescript 独自 enqueue の lifecycle 改善は、必要なら別 issue / proposal に分ける。

---

## Impact

### Impact on target package

- 通常の task / arq metadata 利用には互換影響なし。
- `/tasks/{task_name}/run` の unexpected `500` response detail から内部例外文字列が消えるため、もし client / test が内部例外文字列を直接期待している場合は期待値更新が必要。ただし現時点の `mine-py` source / tests では該当箇所は見つからなかった。
- TaskLog `option_json["traceback"]` を解析している consumer があれば、redaction / truncation 前提に更新が必要。ただし現時点の `mine-py` source / tests では該当箇所は見つからなかった。

### Impact on fast-domain

- fast-domain 側の追加変更は不要。
- downstream 取り込みメモとして、この proposal を維持する。

---

## Migration or rollout notes

Suggested rollout:

1. fast-domain issue #127 の変更を確定する。
2. `mine-py/submod/fast-domain` を該当 revision に更新する。
3. `mine-py` の未コミット作業と衝突しないタイミングで submodule pointer / lock を更新する。
4. 以下を目安に確認する。

```bash
poetry run pytest tests/domains/voicescript/test_services.py tests/domains/voicescript/test_voice_generation_flow_regression.py -q
poetry run pytest tests/domains/voicescript/test_task_registration.py tests/domains/voicescript/test_arq_registration.py -q
poetry run pytest tests/domains/ani_niconico/test_ani_niconico_task_detail_modules.py tests/domains/ani_video/test_ani_video_tasks.py -q
```

Runtime API 確認が可能な場合:

```bash
poetry run server
# admin token 付きで /tasks/{task_name}/run を sync / async それぞれ smoke check
```

---

## Related files

- `fast-domain/src/fast_domain/invoke/manager.py`
- `fast-domain/src/fast_domain/invoke/service.py`
- `fast-domain/src/fast_domain/invoke/api/routes.py`
- `fast-domain/src/fast_domain/arq/invoke_bridge.py`
- `fast-domain/docs/issues/active/127_arq_invoke_refactoring_perf_security_compat.md`
- `mine-py/pyproject.toml`
- `mine-py/src/domains/voicescript/services/voice_script_service.py`
- `mine-py/src/domains/voicescript/workers/voice_generation_worker.py`
- `mine-py/tests/domains/voicescript/test_services.py`
- `mine-py/tests/domains/voicescript/test_voice_generation_flow_regression.py`

---

## Discussion log

### 2026-05-10

- `mine-py` の source / tests で fast-domain issue #127 の変更点に対する直接依存を検索した。
- `TaskLogManager`, `enqueue_invoke_task`, `CachedTaskMetadata`, `CronTaskMetadata`, `TaskLog.option_json["traceback"]` の直接利用は見つからなかった。
- `mine-py` は `submod/fast-domain` editable path dependency なので、修正反映には submodule 更新が必要と判断した。
- `mine-py` worktree には既存の未コミット変更があるため、この確認では `mine-py` 側のファイル編集は行っていない。

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
