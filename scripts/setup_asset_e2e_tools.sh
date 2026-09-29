#!/usr/bin/env bash
set -euo pipefail

CHECK_ONLY=false
FFMPEG_PACKAGE_VERSION=""
TOOLS=(ffmpeg yt-dlp)
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

log() {
  printf '%s\n' "$*"
}

usage() {
  cat <<'EOF'
Usage: ./scripts/setup_asset_e2e_tools.sh [options]

Install or verify fast-domain asset runtime tools. This script owns the
installation mechanism; callers decide which hosts and deployment phases use it.

Options:
  --check, --dry-run              Report readiness without installing anything.
  --tool TOOL                     Select ffmpeg, ffprobe, or yt-dlp (repeatable).
  --ffmpeg-package-version VALUE  Install this exact apt package version.
  -h, --help                      Show this help.
EOF
}

require_command() {
  if ! command -v "$1" >/dev/null 2>&1; then
    log "ERROR: required command not found: $1"
    exit 20
  fi
}

parse_args() {
  local selected_tools=()
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --check|--dry-run)
        CHECK_ONLY=true
        ;;
      --tool)
        shift
        [[ $# -gt 0 ]] || { log "ERROR: --tool requires a value"; exit 20; }
        selected_tools+=("$1")
        ;;
      --ffmpeg-package-version)
        shift
        [[ $# -gt 0 ]] || { log "ERROR: --ffmpeg-package-version requires a value"; exit 20; }
        FFMPEG_PACKAGE_VERSION="$1"
        ;;
      -h|--help)
        usage
        exit 0
        ;;
      *)
        log "ERROR: unknown option: $1"
        usage
        exit 20
        ;;
    esac
    shift
  done

  if [[ ${#selected_tools[@]} -gt 0 ]]; then
    TOOLS=("${selected_tools[@]}")
  fi
  for tool in "${TOOLS[@]}"; do
    case "$tool" in
      ffmpeg|ffprobe|yt-dlp) ;;
      *)
        log "ERROR: unsupported tool: $tool"
        exit 20
        ;;
    esac
  done
}

apt_command() {
  if [[ "$(id -u)" -eq 0 ]]; then
    apt-get "$@"
    return
  fi
  require_command sudo
  sudo -n apt-get "$@"
}

install_ffmpeg_with_apt() {
  local package=ffmpeg
  if [[ -n "$FFMPEG_PACKAGE_VERSION" ]]; then
    package="ffmpeg=$FFMPEG_PACKAGE_VERSION"
  fi

  require_command apt-get
  log "Installing $package with apt-get..."
  apt_command update
  apt_command install -y "$package"
}

install_ytdlp() {
  require_command uv
  log "Syncing the project environment with the YouTube extra..."
  uv sync --inexact --extra youtube
}

check_readiness() {
  local runtime_json status
  require_command uv
  if ! runtime_json="$(uv run asset-runtime-check info --json)"; then
    exit 20
  fi
  set +e
  uv run python -c '
import json
import sys

tools = {tool["name"]: tool for tool in json.loads(sys.argv[1])["tools"]}
selected = sys.argv[2:]
names = {
    "ffmpeg": ("ffmpeg", "ffprobe"),
    "ffprobe": ("ffprobe",),
    "yt-dlp": ("yt-dlp", "node", "yt-dlp-ejs"),
}
failed = False
for selected_tool in selected:
    for name in names[selected_tool]:
        tool = tools[name]
        status = tool["status"]
        detail = tool["version"] or tool["error"] or "no version"
        print(f"{name}: {status} ({detail})")
        failed = failed or status != "ok"
sys.exit(10 if failed else 0)
' "$runtime_json" "${TOOLS[@]}"
  status=$?
  set -e
  if [[ "$status" -eq 0 || "$status" -eq 10 ]]; then
    return "$status"
  fi
  exit 20
}

main() {
  parse_args "$@"
  if "$CHECK_ONLY"; then
    log "Checking selected asset runtime tools without installing..."
    check_readiness
    return
  fi

  local ffmpeg_installed=false
  for tool in "${TOOLS[@]}"; do
    case "$tool" in
      ffmpeg|ffprobe)
        if ! "$ffmpeg_installed"; then
          install_ffmpeg_with_apt
          ffmpeg_installed=true
        fi
        ;;
      yt-dlp)
        install_ytdlp
        ;;
    esac
  done

  log
  log "Runtime readiness:"
  # apt installs system binaries on PATH; user-local installers need a PATH refresh first.
  check_readiness
}

main "$@"
