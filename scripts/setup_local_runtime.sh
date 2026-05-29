#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

log() {
  printf '%s\n' "$*"
}

section() {
  log
  log "== $* =="
}

require_command() {
  if ! command -v "$1" >/dev/null 2>&1; then
    log "ERROR: required command not found: $1"
    return 1
  fi
}

run_step() {
  section "$1"
  shift
  "$@"
}

ensure_alembic_config() {
  uv run python - <<'PY'
from fast_domain.alembic.manager import create_alembic_ini, create_versions_dir

create_alembic_ini()
create_versions_dir()
PY
}

main() {
  require_command uv

  run_step "Generate PostgreSQL compose files" uv run invoke repom.postgres.generate
  run_step "Start PostgreSQL and pgAdmin" uv run invoke repom.postgres.start
  run_step "Generate Redis compose files" uv run invoke repom.redis.generate
  run_step "Start Redis" uv run invoke repom.redis.start
  run_step "Ensure Alembic config" ensure_alembic_config
  run_step "Apply database migrations" uv run invoke repom.migrate
  run_step "Runtime readiness" uv run fast-domain-info

  section "Done"
  log "Local runtime is ready."
  log "Stop Redis:      uv run invoke repom.redis.stop"
  log "Stop PostgreSQL: uv run invoke repom.postgres.stop"
}

main "$@"
