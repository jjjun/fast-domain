---
origin: mine-py#0@aba10e4e
to: fast-domain
reply_to:
created: 2026-06-17
title: TaskLog stdout capture mixes concurrent cron task output
---

# Proposal: TaskLog stdout capture mixes concurrent cron task output

## Problem

mine-py production TaskLog records show messages for some cron tasks containing
stdout from different cron tasks that started in the same minute. This makes
TaskLog.message unreliable for audit and debugging when multiple ARQ cron jobs
run concurrently in one worker process.

This appears to belong to the shared fast-domain invoke/arq execution boundary,
not to a mine-py domain task. The observed capture path is
fast_domain.invoke.service.execute_task_object() using
fast_domain.invoke.io_capture.capture_io().

## Observed Evidence From Mine-py

Environment checked on 2026-06-17 JST:

- Worker process: tasks.worker-start / fast_domain.arq.worker.WorkerSettings
- Registered cron tasks: 40 via tasks.list-cron
- TaskLog table: 8877 rows

Examples from task_logs:

- ani-wiki.save-list has messages beginning with
  "Ani Video Title Reading Agent Summary", which belongs to
  ani-video.request-title-readings.
- voicescript.process-pending-voices has at least one message containing
  "crawl_detail_failed_batch", which belongs to ani-dani or ani-niconico detail
  retry tasks.
- ani-video.request-master-duplicate-checks has several messages containing
  "Agent Request Cleanup Summary", which belongs to agent.cleanup-requests.

Aggregate check since 2026-06-10 JST showed cross-task-looking message
patterns:

- ani-wiki.save-list: 5 messages containing
  "Ani Video Title Reading Agent Summary"
- voicescript.process-pending-voices: 5 messages containing
  "crawl_detail_failed_batch"
- zoo-media.process-intakes: 2 messages containing "crawl_detail_failed_batch"
- ani-video.request-master-duplicate-checks: 6 messages containing
  "Agent Request Cleanup Summary"

Same-minute cron concurrency was present, for example:

- 2026-06-16 22:00 UTC: ani-dani.crawl-detail-failed,
  voicescript.process-pending-voices, zoo-media.process-intakes
- 2026-06-16 22:10 UTC: ani-niconico.crawl-detail-failed,
  ani-video.request-title-readings
- 2026-06-16 18:20 UTC: agent.cleanup-requests,
  ani-video.request-master-duplicate-checks

## Requested Scope

Please triage this in fast-domain. This proposal intentionally does not
prescribe an implementation approach. It only reports the observed problem and
the suspected shared capture boundary.

## Acceptance Criteria

- fast-domain triages whether concurrent invoke/arq task execution can mix
  TaskLog.message output.
- A repro or regression test is added if the behavior is confirmed.
- TaskLog.message for concurrent ARQ cron jobs no longer records stdout from
  unrelated tasks, or the limitation is explicitly documented if capture is
  intentionally unsupported for concurrent jobs.
