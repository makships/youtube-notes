#!/usr/bin/env bash
# fuelix-secret-guard — git-native pre-commit hook (repo-tracked copy).
#
# Cross-project audit (2026-08) remediation: financial-daily-brief documents
# a "global secret-guard hook" (~/.claude/hooks/fuelix-secret-guard.sh) that
# blocks git commit/add/push. That script is wired as a Claude Code
# PreToolUse(Bash) hook (~/.claude/settings.json) — it reads JSON on stdin
# (`.tool_input.command`) and only fires when Claude Code's own Bash tool
# issues the git command. Verified empirically (2026-08-22): invoked as a
# plain .git/hooks/pre-commit against a real `git commit` (no JSON on
# stdin), that script sees an empty command and no-ops — secrets pass
# through uncaught.
#
# This script is the git-native equivalent: it scans `git diff --cached`
# directly, so it blocks ANY commit path (bare terminal git commit, CI,
# another tool) — not just Claude-Code-mediated ones. It reuses the same
# shared pattern library so detection stays in sync (no duplicated regex).
#
# Install (once per clone — .git/hooks/ is not version-controlled):
#   ./scripts/hooks/install-hooks.sh
#
# Bypass a confirmed false positive: git commit --no-verify

set -euo pipefail

LIB="$HOME/.claude/hooks/secret-scan-lib.sh"
if [ ! -f "$LIB" ]; then
  echo "fuelix-secret-guard: shared pattern library not found at $LIB — skipping scan (fail-open). Set up ~/.claude/hooks/secret-scan-lib.sh to enable this guard." >&2
  exit 0
fi
# shellcheck source=/dev/null
source "$LIB"

SCAN_TEXT="$(git diff --cached 2>/dev/null || true)"
[ -z "$SCAN_TEXT" ] && exit 0

LEAKS="$(secret_scan_text "$SCAN_TEXT")"

if [ -n "$LEAKS" ]; then
  cat >&2 <<EOM
=====================================================================
 BLOCKED: API key / credential pattern detected in staged content
 (fuelix-secret-guard, git-native pre-commit hook)
=====================================================================

 Detected:
${LEAKS}

 To proceed:
   1. Remove the secret from staged content (move to .env / a secret
      store, then ensure it's gitignored)
   2. Re-stage and retry the commit
   3. If this is a false positive: git commit --no-verify
=====================================================================
EOM
  exit 1
fi

exit 0
