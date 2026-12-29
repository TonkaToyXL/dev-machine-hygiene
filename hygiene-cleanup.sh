#!/usr/bin/env bash
# Hygiene cleanup — archive-first, reversible
# Usage: ./hygiene-cleanup.sh           # dry-run
#        ./hygiene-cleanup.sh --execute
set -euo pipefail

EXECUTE=false
[[ "${1:-}" == "--execute" ]] && EXECUTE=true

ARCHIVE="$HOME/Projects/Archive/$(date +%Y-%m)-machine-hygiene"
LOG_DIR="$ARCHIVE/logs"
if $EXECUTE; then
  mkdir -p "$ARCHIVE"/{codex-tmp,orphan-venvs,empty-stubs,installers,dmgs,misc,logs} "$LOG_DIR"
fi

run() {
  if $EXECUTE; then
    "$@"
  else
    echo "[DRY-RUN]$(printf ' %q' "$@")"
  fi
}

# Move into the archive without overwriting or nesting into an earlier entry
archive() {
  local src=$1 dest=$2 n=1
  while [ -e "$dest" ] || [ -L "$dest" ]; do
    dest="$2.$n"
    n=$((n + 1))
  done
  run mv -- "$src" "$dest"
  if $EXECUTE; then
    printf '%q\t%q\n' "$dest" "$src" >>"$ARCHIVE/manifest.tsv"
  fi
}

# False when a project matches, or when a root cannot be searched (e.g. macOS privacy protection)
venv_is_orphan() {
  local root found
  for root in "$HOME/Projects" "$HOME/Documents"; do
    # The trailing slash follows a symlinked root and makes an unreachable target an error
    [ -e "$root" ] || [ -L "$root" ] || continue
    # What earlier cleanups archived is not a live project
    if ! found=$(find "$root/" -maxdepth 5 -type d \( -name '[0-9][0-9][0-9][0-9]-[0-9][0-9]-machine-hygiene' -prune \
      -o -iname "*$1*" -print -quit \) 2>/dev/null) && [ -z "$found" ]; then
      echo "SKIP VENV (could not search $root): $1"
      return 1
    fi
    [ -z "$found" ] || return 1
  done
}

# -samefile also matches an existing "archive" on a case-insensitive filesystem
skip_archive=(-path "$HOME/Projects/Archive")
if [ -e "$HOME/Projects/Archive" ]; then
  skip_archive=(-samefile "$HOME/Projects/Archive")
fi

echo "=== Hygiene Cleanup $(date) mode=$($EXECUTE && echo EXECUTE || echo DRY-RUN) ==="

# Codex marketplace staging
if [ -d "$HOME/.codex/.tmp/marketplaces/.staging" ]; then
  cnt=$(find "$HOME/.codex/.tmp/marketplaces/.staging" -maxdepth 1 -type d -name 'marketplace-upgrade-*' 2>/dev/null | wc -l | tr -d ' ')
  sz=$(du -sh "$HOME/.codex/.tmp/marketplaces/.staging" 2>/dev/null | cut -f1)
  if [ "${cnt:-0}" -gt 5 ] || { [[ "$sz" == *[MGT] ]]; }; then
    archive "$HOME/.codex/.tmp/marketplaces/.staging" "$ARCHIVE/codex-tmp/staging-$(date +%Y%m%d)"
    run mkdir -p "$HOME/.codex/.tmp/marketplaces/.staging"
  fi
fi

# Codex bundled cache (regenerates)
if [ -d "$HOME/.codex/.tmp/bundled-marketplaces" ]; then
  archive "$HOME/.codex/.tmp/bundled-marketplaces" "$ARCHIVE/codex-tmp/bundled-$(date +%Y%m%d)"
fi

# Orphan venvs under ~/.local/venvs with no matching project folder
if [ -d "$HOME/.local/venvs" ]; then
  for v in "$HOME/.local/venvs"/*; do
    [ -d "$v" ] || continue
    name=$(basename "$v")
    if venv_is_orphan "$name"; then
      archive "$v" "$ARCHIVE/orphan-venvs/$name"
    fi
  done
fi

# Broken symlinks in Projects
while IFS= read -r -d '' link; do
  archive "$link" "$ARCHIVE/misc/$(basename "$link")"
done < <(find "$HOME/Projects" "${skip_archive[@]}" -prune -o -type l ! -exec test -e {} \; -print0 2>/dev/null)

# pytest caches
while IFS= read -r -d '' d; do
  archive "$d" "$ARCHIVE/misc/pytest_cache"
done < <(find "$HOME/Projects" "$HOME/Documents" "${skip_archive[@]}" -prune -o -name ".pytest_cache" -type d -prune -print0 2>/dev/null)

# DMGs in Downloads
for f in "$HOME/Downloads/"*.dmg; do
  [ -f "$f" ] || continue
  archive "$f" "$ARCHIVE/dmgs/$(basename "$f")"
done

echo "Done."
