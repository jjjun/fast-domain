#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

log() {
  printf '%s\n' "$*"
}

require_command() {
  if ! command -v "$1" >/dev/null 2>&1; then
    log "ERROR: required command not found: $1"
    return 1
  fi
}

install_ffmpeg_with_apt() {
  local apt_prefix=()

  if [[ "$(id -u)" -ne 0 ]]; then
    if command -v sudo >/dev/null 2>&1; then
      apt_prefix=(sudo)
    else
      log "ERROR: ffmpeg/ffprobe are missing and sudo is not available."
      log "Install ffmpeg manually, then rerun this script."
      return 1
    fi
  fi

  log "Installing ffmpeg with apt-get..."
  "${apt_prefix[@]}" apt-get update
  "${apt_prefix[@]}" apt-get install -y ffmpeg
}

ensure_ffmpeg() {
  if command -v ffmpeg >/dev/null 2>&1 && command -v ffprobe >/dev/null 2>&1; then
    log "ffmpeg and ffprobe are already available."
    return 0
  fi

  if command -v apt-get >/dev/null 2>&1; then
    install_ffmpeg_with_apt
    return 0
  fi

  log "ERROR: ffmpeg/ffprobe are missing and this script only auto-installs them with apt-get."
  log "Install ffmpeg with your OS package manager, then rerun this script."
  return 1
}

ensure_ytdlp() {
  require_command uv

  local python_bin
  python_bin="$(uv run python -c 'import sys; print(sys.executable)')"

  log "Installing/updating yt-dlp in the project Python environment..."
  uv pip install --python "$python_bin" -U yt-dlp
}

show_versions() {
  log
  log "Tool versions:"
  ffmpeg -version | head -n 1
  ffprobe -version | head -n 1
  uv run yt-dlp --version
}

main() {
  ensure_ffmpeg
  ensure_ytdlp
  show_versions

  log
  log "Runtime readiness:"
  uv run fast-domain-info
}

main "$@"
