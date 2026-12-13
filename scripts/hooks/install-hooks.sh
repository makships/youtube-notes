#!/usr/bin/env bash
# Installs this repo's tracked git hooks into .git/hooks/. .git/hooks/ is
# NOT version-controlled, so this must be re-run once per clone (and again
# if scripts/hooks/* changes).
#
# Composes with (never clobbers) any pre-existing .git/hooks/pre-commit: if
# one exists and isn't already our wrapper, it's preserved and chained to
# run BEFORE the secret guard.

set -euo pipefail

REPO_ROOT="$(git rev-parse --show-toplevel)"
# Use --git-path, not "$REPO_ROOT/.git" — in a linked worktree, .git is a
# FILE (a pointer), not a directory, and hooks live in the shared common
# git dir, not per-worktree. --git-path resolves correctly in both cases.
HOOK_DIR="$(git rev-parse --git-path hooks)"
SRC="$REPO_ROOT/scripts/hooks/pre-commit-fuelix-secret-guard.sh"
DEST="$HOOK_DIR/pre-commit"
MARKER="# managed-by: scripts/hooks/install-hooks.sh (fuelix-secret-guard)"

mkdir -p "$HOOK_DIR"

# NOTE ON FAIL-OPEN: .git/hooks/ is shared across ALL worktrees of a repo,
# but scripts/hooks/pre-commit-fuelix-secret-guard.sh is a tracked file that
# only exists on branches that have merged it. If the wrapper below `exec`s
# it unconditionally and a worktree/checkout is sitting on a branch without
# that file (e.g. main, before this feature merges), EVERY commit in EVERY
# worktree would hard-fail. So the wrapper checks the file exists first and
# fails open (allows the commit, prints a warning) if it doesn't — never a
# silent unconditional exec.
if [ -f "$DEST" ] && ! grep -qF "$MARKER" "$DEST" 2>/dev/null; then
  echo "Existing .git/hooks/pre-commit found — preserving it as pre-commit.pre-fuelix-guard and chaining."
  mv "$DEST" "$HOOK_DIR/pre-commit.pre-fuelix-guard"
  cat > "$DEST" <<WRAP
#!/usr/bin/env bash
$MARKER
set -e
"\$(git rev-parse --git-path hooks)/pre-commit.pre-fuelix-guard" "\$@"
GUARD="\$(git rev-parse --show-toplevel)/scripts/hooks/pre-commit-fuelix-secret-guard.sh"
if [ -f "\$GUARD" ]; then
  exec "\$GUARD" "\$@"
else
  echo "fuelix-secret-guard: \$GUARD not found on this branch — skipping scan (fail-open)." >&2
  exit 0
fi
WRAP
else
  cat > "$DEST" <<WRAP
#!/usr/bin/env bash
$MARKER
GUARD="\$(git rev-parse --show-toplevel)/scripts/hooks/pre-commit-fuelix-secret-guard.sh"
if [ -f "\$GUARD" ]; then
  exec "\$GUARD" "\$@"
else
  echo "fuelix-secret-guard: \$GUARD not found on this branch — skipping scan (fail-open)." >&2
  exit 0
fi
WRAP
fi

chmod +x "$DEST"
echo "Installed fuelix-secret-guard pre-commit hook -> $DEST"
