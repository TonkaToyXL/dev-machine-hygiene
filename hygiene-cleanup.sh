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
    if [ -z "$(find "$HOME/Projects" "$HOME/Documents" -maxdepth 5 -type d -iname "*${name}*" -print -quit 2>/dev/null)" ]; then
      archive "$v" "$ARCHIVE/orphan-venvs/$name"
    fi
  done
fi

# Broken symlinks in Projects
while IFS= read -r -d '' link; do
  archive "$link" "$ARCHIVE/misc/$(basename "$link")"
done < <(find "$HOME/Projects" -path "$HOME/Projects/Archive" -prune -o -type l ! -exec test -e {} \; -print0 2>/dev/null)

# pytest caches
while IFS= read -r -d '' d; do
  archive "$d" "$ARCHIVE/misc/pytest_cache"
done < <(find "$HOME/Projects" "$HOME/Documents" -path "$HOME/Projects/Archive" -prune -o -name ".pytest_cache" -type d -prune -print0 2>/dev/null)

# DMGs in Downloads
for f in "$HOME/Downloads/"*.dmg; do
  [ -f "$f" ] || continue
  archive "$f" "$ARCHIVE/dmgs/$(basename "$f")"
done

echo "Done."
