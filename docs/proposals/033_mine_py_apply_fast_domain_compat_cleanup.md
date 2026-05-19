# Proposal #033: mine-py apply fast-domain compatibility cleanup

## Metadata

| Item | Value |
|------|---|
| ID | 033 |
| Target package | `mine-py` |
| Type | `migration` |
| Status | `proposed` |
| Created | 2026-05-19 |
| Updated | 2026-05-19 |

---

## Summary

fast-domain removed several backward-compatibility APIs that were retained only
for old downstream consumers. mine-py mostly already uses the current API, but
one route still imports and uses the removed `fast_domain.schemas.ItemResponse`.

mine-py should update that one route to use `GenericItemResponse[...]` before or
while merging the fast-domain submodule update.

---

## Background

fast-domain issue `154_dependencies_backward_compat_and_dead_code` removed:

- non-generic CRUD response models:
  `ListResponse`, `ItemResponse`, `CreateResponse`, `UpdateResponse`,
  `DeleteResponse`
- `fast_domain.dependencies` response-model re-exports
- `fast_domain.dependencies.create_repository_instance` /
  `get_model_from_repository_class` re-exports
- `FileConfig.upload_general_path`,
  `resolve_upload_general_path(...)`, `get_category_dir(...)`
- `TaskLog.is_running` and `TaskLogFilterParams.is_running`
- `CachedTaskMetadata`

After this cleanup, direct imports of those compatibility names fail.

---

## Current state and problem

### Current state

Searches against mine-py source, tests, and docs found no direct mine-py usage
of the removed file config helpers, task log `is_running` filter/property,
`CachedTaskMetadata`, or repository introspection re-export.

One direct schema import remains:

- `src/domains/voicescript/api/voice_script_routes.py`
  imports `ItemResponse` from `fast_domain.schemas`
  and uses it as the response model for
  `PATCH /voice_scripts/{script_id}/reorder_scenes`.

### Problem

With the cleaned-up fast-domain on `PYTHONPATH`, importing that route fails:

```text
ImportError: cannot import name 'ItemResponse' from 'fast_domain.schemas'
```

Because `src.domains.voicescript.api.routes` imports `voice_script_routes`, this
also blocks other voicescript route imports.

---

## Proposed change

### Proposal

In `src/domains/voicescript/api/voice_script_routes.py`:

1. Remove `ItemResponse` from the `fast_domain.schemas` import.
2. Change the reorder endpoint response model from `ItemResponse` to
   `GenericItemResponse[VoiceScriptResponse]`.

Expected shape remains the same:

```json
{
  "item": {
    "...": "VoiceScriptResponse"
  }
}
```

Suggested patch:

```python
from fast_domain.schemas import (
    GenericDeleteResponse,
    GenericItemResponse,
    GenericListResponse,
)

...

@script_router.patch(
    "/voice_scripts/{script_id}/reorder_scenes",
    response_model=GenericItemResponse[VoiceScriptResponse],
)
def reorder_voice_script_scenes(...):
    ...
```

### Non-goals

- Do not change the response body returned by `reorder_voice_script_scenes`.
- Do not migrate unrelated domain-specific response classes whose names merely
  end in `ItemResponse` or `ListResponse`.
- Do not change fast-domain behavior from mine-py.

---

## Impact

### Impact on target package

The change is source-compatible at the HTTP contract level because the endpoint
still returns `{"item": ...}`. The impact is limited to import compatibility and
OpenAPI schema naming.

### Impact on fast-domain

No further fast-domain changes are required. fast-domain has already removed the
compatibility alias and now exposes the generic response models as the canonical
API.

---

## Migration or rollout notes

Recommended order:

1. Merge or update the fast-domain submodule in mine-py.
2. Apply the `voice_script_routes.py` response-model import/update.
3. Verify import and route startup.

Suggested checks:

```powershell
uv run python -c "import src.domains.voicescript.api.voice_script_routes"
uv run pytest tests/domains/voicescript -q
```

If there is no focused voicescript test set available, run a broader API import
or app startup test that includes voicescript routers.

---

## Related files

- `fast-domain/src/fast_domain/schemas.py`
- `fast-domain/src/fast_domain/dependencies.py`
- `mine-py/src/domains/voicescript/api/voice_script_routes.py`

---

## Discussion log

### 2026-05-19

- Verified mine-py source, tests, and docs for direct usage of removed
  fast-domain compatibility APIs.
- Found one required mine-py change:
  `fast_domain.schemas.ItemResponse` in `voice_script_routes.py`.
- Confirmed the route import fails with the cleaned-up fast-domain on
  `PYTHONPATH`.

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
