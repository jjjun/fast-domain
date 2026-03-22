# Issue 030 Client Handover

This note is for handing server-side confirmation results back to the client team for Issue #030.

## Summary

The client-side direction is mostly compatible with the current server implementation.

Approved as-is:

- removing fixed client defaults for `fps=30`
- removing fixed client defaults for `codec="h264"`
- treating `fps` and `codec` as optional input fields
- treating returned video technical metadata as provisional until server verification

Needs wording fixes before final alignment:

- do not describe `fps` / `codec` as `nullable`
- do not include `webm` / `mov` validation cases in the current generic video upload contract
- clarify that ARQ-disabled fallback is a server-side manual verification flow, not a generic HTTP finalize API

## Confirmed Server Behavior

### Request contract

Current `POST /assets/videos` behavior:

- `fps` may be omitted
- `codec` may be omitted
- omission does not cause validation errors
- width / height / duration handling stays compatible with the current multipart form contract

Important wording detail:

- the server currently accepts omission by using endpoint defaults
- this is not the same as a true `nullable` API contract
- client and schema wording should use `optional` or `omittable`, not `nullable`

### Create-time behavior

When video upload succeeds:

- create response succeeds even if `fps` and `codec` were omitted
- returned video metadata is provisional
- `verification_status` is `pending` on create

### Verification behavior

For video assets, verification recalculates:

- `width`
- `height`
- `fps`
- `duration_ms`
- `codec`

If server-measured values differ from client-provided values:

- detail row values are overwritten by verified values
- status becomes `mismatch`

If values match:

- status becomes `verified`

If verification cannot complete:

- status becomes `verification_failed`

### ARQ-disabled environments

If ARQ is disabled:

- create still succeeds
- video metadata still has provisional semantics
- automatic post-create verification does not run
- correction requires server-side manual verification

Important clarification for client discussion:

- there is no generic HTTP endpoint that finalizes provisional video metadata
- the current fallback is server-side task execution

## Current Server Constraints

### Video format support

The current generic video upload flow accepts only `.mp4`.

That means the following should not be listed as expected-success validation cases for the current server contract:

- `webm`
- `mov`

If broader container support is wanted, that is a separate server change.

## Recommended Client-Side Wording

Use wording like this:

- `fps` is optional and sent only when available and valid
- `codec` is optional and sent only when available and non-empty
- omitted fields are accepted by the current server create API
- returned video metadata may be provisional until verification completes

Avoid wording like this:

- `fps` / `codec` are nullable in the server contract
- clients can finalize verification through a generic HTTP endpoint
- `webm` / `mov` are part of the currently supported generic video upload contract

## Suggested Updates To The Client Confirmation Sheet

1. In API/schema alignment, replace `optional/nullable intent` with `optional-by-omission intent`.
2. In ARQ-disabled notes, state that manual verification is server-side operational flow.
3. In validation cases, remove `webm` and `mov` from the expected-success list.

## Server Verdict

Result:

- approved with wording fixes

Short handover comment:

`Server confirmation completed for Issue #030. Optional fps/codec input is compatible with the current server create flow. Please update the wording from nullable to optional-by-omission, remove webm/mov success cases from the current contract, and clarify that ARQ-disabled fallback is a server-side manual verification flow rather than a generic HTTP endpoint.`
