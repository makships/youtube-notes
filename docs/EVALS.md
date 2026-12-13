# Evaluation Discipline

How we know this project's outputs are correct, not just that the code runs. The four-lane eval map.

> **Maintained by `evals-as-first-class`.** Surfaced at `brainstorm-to-design` exit, plan-audit, and feature-complete checkpoints. Empty lanes are honest signals (not yet relevant) — abandoned lanes are the failure mode this discipline prevents.

---

## Distinction from related artifacts

This is NOT the same as:

- **Tests (`tests/`)** — input/output contracts the developer wrote. Tests answer "does this function do what I said?"
- **Gates** (runtime invariants like NaN-checks, schema validation, lookahead-prevention) — answer "is the system state valid?"
- **Monitoring** — production telemetry; latency, error rates. Answers "is the system healthy in production?"
- **Adversarial review** — answers "what could break?"

**Evals** answer: "is the *output* actually good, vs ground truth or a reference?" A project can pass tests, gates, monitoring, and adversarial review and still produce silently-wrong outputs.

---

## The four lanes

### Lane 1: Output evals — Is the summary actually a good summary?

> The load-bearing lane for this project — summarization quality is the user-facing deliverable. If summaries are confidently wrong or hallucinated, every downstream "I'll search my notes" workflow rots from the inside.

Candidate checks (to be locked at brainstorm exit):

- **Golden-transcript corpus** — 10–20 hand-curated transcripts (mix: 20-min tutorial, 1hr talk, 3hr podcast) with hand-written reference summaries. New model/prompt versions evaluated against this set.
- **LLM-as-judge scoring** — separate judge model (Haiku) rates each summary 1–5 on faithfulness, completeness, and concision against the source transcript. Track score distribution per change.
- **Faithfulness spot-check** — random-sample 5% of generated summaries each session; manually verify no fabrications against the source. Track hallucination rate as a leading indicator.
- **Length / structure adherence** — summaries match the prompted markdown structure (headings present, bullets where expected, no runaway prose).

(populated with concrete pass thresholds at brainstorm exit)

### Lane 2: System/engine evals — Is the machinery itself correct?

- **Transcript fidelity** — what we capture matches what was actually spoken. Sample N videos; diff our transcript against a known-good source (YouTube's official transcript export or a hand-typed reference).
- **Chunking correctness** — for long videos, verify chunk boundaries don't split mid-sentence or drop content (token count of chunks sums to total ± overlap).
- **Cost-cap enforcement** — when a batch would exceed the configured cost ceiling, the system halts cleanly with a resumable state, NOT silently completes a $50 run.
- **Idempotency** — re-running the pipeline on the same video produces the same output (or makes a deliberate, explicit decision to overwrite).
- **Adversarial inputs** — private/deleted/region-locked videos surface clear errors, not silent empty outputs. Videos with no captions and no audio get a clean failure mode (not a fabricated summary).

(populated as machinery surface stabilizes)

### Lane 3: Agent / LLM evals — Are LLM-driven layers producing quality outputs?

This project IS an LLM pipeline — Lane 1 and Lane 3 overlap heavily. Specifically:

- Golden-output corpus (see Lane 1)
- LLM-as-judge scoring (see Lane 1)
- **Regression tracking across model upgrades** — when Fuel iX rolls a new Claude version or we switch tier (Haiku → Sonnet), re-run the golden corpus and compare distributions. Catch silent regressions before they pollute the notes vault.
- **Prompt-edit regression** — every prompt change re-runs the golden corpus; reject changes that improve some categories while regressing others without a deliberate trade-off note in PRD.
- **Cost regression** — track $/video over the corpus. Sudden cost spikes are also an eval failure.

### Lane 4: Feedback loop — Are we capturing what we learn?

Even before the other lanes have data, Lane 4 ships from day one:

```yaml
# experiments/<ts>-<name>/retro.yaml
surprise: <one line: what was unexpected about this run?>
hypothesis_for_next_iter: <one line: what should we try next?>
regret: <one line, optional: what would I do differently?>
would_change: <one line, optional: what should the platform itself change?>
```

Captured per validation-experiment, per prompt iteration, per model swap. Compounds across the project's lifetime — the cheapest lane to start, the highest-leverage when looking back.

---

## When each eval runs

| Eval | Trigger | Owner | Last run |
|---|---|---|---|
| Golden-corpus judge scoring | Pre-merge on any prompt/model change | manual / future CI | not yet |
| Faithfulness spot-check | Per session that ships new notes | manual | not yet |
| Cost regression | Pre-merge on any LLM-touching change | manual | not yet |
| Transcript fidelity | Quarterly + on transcript-provider change | manual | not yet |

---

## Pre-design validation gate (Phase 1 — completed 2026-05-17)

- [x] Fetch 1 transcript via youtube-transcript-api → 2,798 segments, ~24K input tokens, free
- [x] Summarize 1 transcript via Fuel iX Haiku 4.5 → 5,513 output tokens, ~$0.06, no truncation
- [ ] Same transcript via Sonnet 4.6 → DEFERRED to Phase 2 (cost delta easy to measure; quality not gating)
- [x] Render 1 generated note in editorial HTML → 51KB, 96 clickable timestamps, mistune handles tables
- [ ] Pull 1 video from Google Drive via MCP → DEFERRED to Phase 3 (Drive ingestion phase)
- [x] Baseline cost: **~$0.06 per 100-min video** (Haiku, no cache). With cache: ~$0.025 per re-derivation.

## Empirical learnings folded into EVALS

From the probe (V12) against a real 100-min Wyckoff video:

1. **8K output cap is sufficient** for logical-flow content (vs chapter-mirroring which hit the cap). Map-reduce chunking is not needed for typical 30-90 min videos. Re-open trigger: first video where output truncates.

2. **LLM emits timestamps as RANGES** `[mm:ss–mm:ss]` more often than single points. Regex coverage must include both. Caught at V12; folded into `scripts/probe_pipeline.py:post_process_html`.

3. **LLM tends to wrap entire response in ```fences when given an explicit markdown format example.** Defensive strip of outer fences required before mistune. Caught at V12; folded into pipeline.

4. **Concept grouping target 5-7 → LLM produces 5-9.** Within tolerance. Tighter cap via prompt instruction works if needed. Currently produces 8-9 concepts on a 100-min dense video.

5. **Description-link extraction works in same LLM call** at zero marginal cost. Filter aggressively (skip social media, subscribe prompts, contact emails, disclaimers). LLM handles this reliably.

## Golden corpus (Lane 1+3 — pending build)

Plan: 5-7 hand-curated transcripts spanning the 3 named topics (finance / ai / study) with hand-written reference summaries. After every prompt change, re-run notes recipe across all and LLM-as-judge (Haiku) scores 1-5 on faithfulness / completeness / conciseness.

**Current corpus**: 1 transcript (Wyckoff trading course, finance, 100 min). Add 4-6 more to complete the seed:
- [ ] 1 short AI talk (15-30 min)
- [ ] 1 medium AI tutorial (45-75 min)
- [ ] 1 study/programming tutorial (30-60 min)
- [ ] 1 long-form podcast (90+ min) — to validate the map-reduce path when we wire it
- [ ] 1 short Drive video — to exercise Whisper path
- [ ] (optional) 1 multi-speaker interview — to test speaker-handling

Hand-written reference summary for each → judge model scores → regression dashboard.

## Other lanes

**Lane 2 (system/engine):** see PRD.md decision list. Smoke tests + cache verification + cost-cap enforcement land with Phase 2 module-ization.

**Lane 4 (feedback loop):** per-probe retro YAML in `probe-outputs/<video-id>/retro.yaml`. Captures: what was unexpected, hypothesis for next iteration, regret. Populated retroactively for the Wyckoff probe; standing pattern going forward.

---

## Open questions

- What's the acceptable cost ceiling per video? Per playlist? (Anchor at brainstorm.)
- For "completeness," do we evaluate against a reference summary (subjective) or against transcript chunk coverage (objective but noisy)? Probably both.
- How do we evaluate summaries of content we haven't watched? (At some point we trust the pipeline — what's the entry criterion?)

---

## What this doc is NOT

- Not a list of unit tests (those live in `tests/`)
- Not a runbook for production monitoring
- Not a substitute for adversarial review (that's a separate skill)
- Not a place to defer evals — empty lanes should say "not yet relevant" with a trigger condition for when they become so
