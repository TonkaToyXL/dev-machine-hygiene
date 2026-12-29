#!/usr/bin/env bash
# Quick hygiene scan — flags orphans, no destructive actions
set -euo pipefail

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

echo "=== Hygiene Scan $(date +%Y-%m-%d) ==="

echo ""
echo "-- Empty dirs (Documents, maxdepth 2) --"
# Finder's .DS_Store does not make a folder non-empty
# shellcheck disable=SC2016
find "$HOME/Documents" -maxdepth 2 -type d \
  -exec sh -c 'c=$(ls -A "$1") && { [ -z "$c" ] || [ "$c" = .DS_Store ]; }' sh {} \; \
  -print 2>/dev/null || true

echo ""
echo "-- Orphan venvs (~/.local/venvs with no matching project) --"
for v in "$HOME/.local/venvs"/*; do
  [ -d "$v" ] || continue
  name=$(basename "$v")
  if venv_is_orphan "$name"; then
    echo "ORPHAN VENV: $v ($(du -sh "$v" | cut -f1))"
  fi
done

echo ""
echo "-- Broken symlinks in Projects --"
find "$HOME/Projects" "${skip_archive[@]}" -prune -o -type l ! -exec test -e {} \; -print 2>/dev/null || true

echo ""
echo "-- Codex staging bloat --"
STAGING="$HOME/.codex/.tmp/marketplaces/.staging"
if [ -d "$STAGING" ]; then
  sz=$(du -sm "$STAGING" | cut -f1)
  cnt=$(find "$STAGING" -maxdepth 1 -type d -name 'marketplace-upgrade-*' 2>/dev/null | wc -l | tr -d ' ')
  echo "Codex staging: ${sz}MB ($cnt dirs)"
  [ "$sz" -gt 500 ] && echo "WARN: run ./hygiene-cleanup.sh --execute"
fi

echo ""
echo "-- Code manifests outside ~/Projects --"
find "$HOME/Documents" -maxdepth 3 \( -name package.json -o -name pyproject.toml \) 2>/dev/null || true

echo ""
echo "-- Name-pattern orphans --"
find "$HOME/Projects" "$HOME/Documents" -maxdepth 3 -type d \
  \( -iname '*copy*' -o -iname '*backup*' -o -iname '*-old' -o -iname '*_old' -o -iname '*tmp*' \) \
  2>/dev/null | head -20 || true

echo ""
echo "=== Scan complete ==="
