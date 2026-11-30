#!/usr/bin/env bash
# Link the crossfire and shipping skills into Claude Code and Codex, and put the
# crossfire command on PATH. Safe to run again; it only replaces its own links.
set -euo pipefail
repo="$(cd "$(dirname "$0")" && pwd)"
bin_dir="${CROSSFIRE_BIN_DIR:-$HOME/.local/bin}"

link() {  # link <target> <path>
  if [ -e "$2" ] && [ ! -L "$2" ]; then
    echo "skip: $2 exists and is not a link" >&2
    return
  fi
  ln -sfn "$1" "$2"
  echo "linked $2 -> $1"
}

for home in "$HOME/.claude/skills" "${CODEX_HOME:-$HOME/.codex}/skills"; do
  mkdir -p "$home"
  for skill in crossfire shipping; do
    link "$repo/skills/$skill" "$home/$skill"
  done
done

mkdir -p "$bin_dir"
chmod +x "$repo/bin/crossfire"
link "$repo/bin/crossfire" "$bin_dir/crossfire"
case ":$PATH:" in
  *":$bin_dir:"*) ;;
  *) echo "note: add $bin_dir to PATH to run 'crossfire' directly" ;;
esac
crossfire_cmd="$bin_dir/crossfire"
"$crossfire_cmd" config --repo-dir "$repo" >/dev/null && echo "crossfire config: ok"
