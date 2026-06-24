---
origin: mine-js-monorepo#0@8765665e
to: fast-domain
reply_to: 
created: 2026-06-24
title: Add task log created-at range filters for dashboard today view
---

# Proposal: Add task log created-at range filters for dashboard today view

## Context

The mine-dashboard Tasks screen wants to add a small toggle in the existing task log filter popover to show only task logs created today.

The dashboard currently calls `GET /tasks/logs` through `mine-server-agent`. The generated OpenAPI for this endpoint exposes pagination, sorting, task name, status, `error_only`, `exclude_task_names`, and `exclude_task_name_patterns`, but it does not expose a created-at date range filter.

Client-side filtering after pagination would produce incorrect UX: a fetched page can become empty even when later pages contain matching logs, and `total` / `hasMore` would no longer match the visible result set.

## Requested capability

Please add API-side filtering support to `GET /tasks/logs` so a client can request task logs whose `created_at` falls within a date-time range.

The dashboard use case is:

- Show only task logs created during the user's current day.
- Keep pagination and total counts correct.
- Combine this filter with existing filters such as `task_name`, `status`, `exclude_task_names`, and `exclude_task_name_patterns`.

A straightforward consumer contract would be two optional query parameters such as:

- `created_at_after` or `created_at_from`
- `created_at_before` or `created_at_to`

The exact parameter names and implementation details can follow fast-domain conventions. The important behavior is that the date range is applied before pagination and total-count calculation.

## Notes

- The dashboard intends to compute today as a half-open range: start of today inclusive, start of tomorrow exclusive.
- The dashboard likely wants to filter by `created_at`, not `started_at`, because the requested UI is about task log creation date.
- If fast-domain already has a preferred generic range-filter naming scheme for repository fields, please use that scheme and expose it in OpenAPI so `mine-server-agent` can regenerate types.

## Follow-up in mine-js-monorepo

After this API capability is available, mine-js-monorepo can regenerate the OpenAPI client and add the Tasks popover toggle that sends the created-at range query parameters.
