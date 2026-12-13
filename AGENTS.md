# AGENTS.md — youtube-notes

Cross-tool conventions for Claude Code + Cursor working on this repo. Both tools auto-read this file. **This file holds only the cross-tool subset** — see [`CLAUDE.md`](CLAUDE.md) for project-specific conventions, status, security rules, and the open output-destination question. Cursor reads both.

**Project status (2026-05-21):** Phase 4 complete; Phase 3 (Drive ingestion) modules built but uncommitted — see `docs/HANDOFF.md` preconditions. Brainstorm locked at `docs/PLAN.md` (symlinks to `~/.claude/plans/youtube-notes-design.md`).

## Lane contract

| Lane | Tool | Default model |
|---|---|---|
| Design, plan-lock, PR review (G5), drift-check (G5.5), merge, unknown debug, security review | **Claude Code** | Opus 4.7 |
| Locked-plan implementation, mechanical refactors, test-fix loops, known-failure debug | **Cursor** | Composer 2.5 |
| Surgical edit where wrong choice = bug | **Cursor** | Sonnet 4.6 (via Cursor) |

**Cardinal rule:** Cursor opens PRs; Claude merges **via the PR review UI only**. Cursor does NOT invoke `gh pr merge`, apply auto-merge labels, or push to `main`. Branch protection isn't the enforcement — discipline + per-merge telemetry in `docs/SESSION-LOG.md` ("merged via:") is.

## PR-first

- Branch name: `cursor/<slice-name>`
- Draft PR allowed early for CI visibility
- Mark Ready for Review only when `docs/HANDOFF.md#completion-checklist` is filled and tests pass
- Link `docs/HANDOFF.md` in PR description; PR template at `.github/pull_request_template.md` forces this

## Diff budget

Target **<300–400 LOC** per PR. Split larger work before starting, not after blowing the budget.

## Non-deviation rule

Follow `docs/PLAN.md` + `docs/HANDOFF.md`.

**Allowed without approval (log in PR description):**
- Local refactors inside files Cursor is already touching
- Removing duplication within slice scope
- Naming/structure improvements in touched files — **must match the nearest existing module's conventions**
- Additional tests

**Requires `docs/PLAN.md#proposed-changes` + pause for Claude:**
- New runtime or dev dependencies (`requirements.txt` / `requirements-dev.txt`)
- Public API changes (CLI flags, FastAPI endpoints, exported types, cross-module function signatures)
- Touching files outside the slice's declared write-scope
- Architecture changes (new top-level modules, layering shifts, data-model changes)
- **Renaming, removing, OR restructuring** instrumentation/telemetry fields: `prompt_tokens`, `completion_tokens`, `cache_read_tokens`, `cache_create_tokens`, `llm_elapsed_sec`
- Closing the output-destination openness (Option A/B/C in `CLAUDE.md`) — that remains undecided

## Pre-flight (Cursor's first action per slice)

Before writing code, post the planned file-touch list + approximate LOC per file to a PR comment (or chat if no PR yet). If the list exceeds HANDOFF write-scope, stop and escalate.

## Escalation triggers

Cursor stops self-iterating and pings Claude when:

- >2–3 fix cycles with no progress (3-hypothesis cap from `systematic-debugging`)
- Ambiguity not resolved by `HANDOFF` + `PLAN`
- Multi-system or unknown failure mode (cross-module debug)
- Security-sensitive change (auth, secrets, input validation, OAuth scope changes)
- Diff budget about to blow (>400 LOC and slice isn't done)
- Read-scope expansion needed — Cursor wants to read a file not listed in HANDOFF read-scope to understand context

How: append numbered entry to `docs/HANDOFF.md#open-questions`, post on draft PR (or chat), stop until Claude responds.

## Handoff mechanics

**Claude → Cursor:** Claude writes `docs/HANDOFF.md` for the slice. Cursor reads `AGENTS.md` → `CLAUDE.md` → `docs/HANDOFF.md` → relevant `docs/PLAN.md` section.

**Cursor → Claude:** Cursor fills `docs/HANDOFF.md#completion-checklist` with real proof (not paraphrase), appends sigil-format one-liner to `docs/SESSION-LOG.md`, marks PR Ready for Review.

**SESSION-LOG sigil format for Cursor entries** (HTML comment so `session-log` skill skips them on consolidation):

```
<!-- [Cursor/composer-2.5] YYYY-MM-DD HH:MM — <slice>. Tests: <summary>. Deviations: <none/link to PLAN#proposed-changes> -->
```

## Claude PR review gates (before merge)

1. **G5 code review** (`review` skill) — correctness, maintainability, test coverage
2. **G5.5 plan-drift-check** against `docs/PLAN.md`
3. **Verify completion checklist** has real test/lint output (not paraphrase)
4. **Telemetry shape unchanged** if diff touches LLM call sites; PR must include a telemetry-shape assertion test if a new call site was added
5. **Output-destination openness preserved** (no Option A/B/C decision silently closed in code)
6. **No real URLs, credentials, OAuth tokens** in any new fixtures
7. **If sensitive surface** (auth, secrets, input validation, OAuth scope): also `security-review`
8. **Merge via PR review UI**; append structured wrap to `docs/SESSION-LOG.md`: G5 result, G5.5 result, merge SHA, 2 metrics (drift proposed Y/N + link; actual Cursor input tokens), follow-ups, "merged via:" telemetry

## Conventions

See [`CLAUDE.md#conventions`](CLAUDE.md) for the canonical list: Python 3.11+, `.venv/` interpreter, `ruff check .` + `ruff format .`, `pytest`, Fuel iX gateway, TDD-by-default, fixture rules (synthetic only), security rules (no hardcoded secrets, Fuel iX key in env), cost-anchored design, prompt-caching invariant, commit-message format.

**Note:** The repo also contains a stray `venv/` directory — do NOT use it. `.venv/` is canonical per `CLAUDE.md`.

## Cursor rules

Pilot starter set (2 rules only — keep Cursor's context lean):

- [`verification-before-completion.mdc`](.cursor/rules/verification-before-completion.mdc) — load-bearing; cheap models over-claim done
- [`systematic-debugging.mdc`](.cursor/rules/systematic-debugging.mdc) — fires the 3-hypothesis escalation

Canonical bodies at `~/.claude/skills/<name>/SKILL.md`. The `.mdc` files in `.cursor/rules/` are inline copies with a sync-discipline header — **do NOT edit `.mdc` files directly**. Edit the skill and re-sync.

Candidates to add only if pilot retro shows the need: `shell-command-quality`, `test-driven-development`, `brainstorm-to-design`.

## What this file is NOT

- Not a substitute for [`CLAUDE.md`](CLAUDE.md) — project conventions and status live there
- Not a substitute for `docs/PLAN.md` — locked decisions live there
- Not a backlog — see `docs/BACKLOG.md`
- Not a free-form journal — `docs/SESSION-LOG.md` rolls; Cursor entries use the sigil format
