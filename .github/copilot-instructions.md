# GitHub Copilot Instructions for fast-domain

Use `AGENTS.md` as the canonical source for repository guidance and shared rules.

## Essential instructions

Do not edit files under `submod/`. If a submodule change is needed, propose it to the owning project and update the pointer only after that change lands. After updating `submod/repom`, run `uv lock` and commit `uv.lock` with the pointer update.

## Verification commands

Use the contributor setup and run the lockfile check, lint, and tests before completing work:

```bash
uv sync --all-extras --dev
uv lock --check
uv run ruff check src tests --no-cache
uv run pytest
```
