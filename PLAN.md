# PLAN — Invoice Product Code Resolver (v2)

## Goal and audience
Turn messy, hand-typed invoice lines from a UK door supplier into supplier product codes,
with calibrated ASSIGN / REVIEW (top-3) / NO_MATCH decisions. It is a **portfolio project
for AI / ML Engineer interviews**. The private repo goes public once the pre-publication
checklist passes.

Full detail (approach, success criteria, repo layout, phase-by-phase checklist, interview
mapping, pre-publication checklist) lives in [`docs/03_plan.md`](docs/03_plan.md). This
file is the short operational view, and the two are kept consistent.

## Decisions (with reasons)
- **CPU only.** No GPU is available. GPU work (phase 9) waits for a small Vast.ai budget.
- **LLM is a core stage, hard-capped.** Claude Haiku via the API, with a £10 project cap
  enforced in code ($4 total and $1 per run by default), a disk cache, and a rules-only
  fallback. Reason: the AI-engineering framing matters for the target roles, and the
  money is real.
- **Deanta keys are synthetic** and built from attributes, because Deanta publishes no codes.
- **Catalogue v1 is frozen** for this evaluation so labels and metrics stay comparable.
  Expansion happens as versioned catalogues with before/after numbers.
- **Evaluation first, with a time split.** Dev (older invoices) is for tuning. Test (newest
  invoices) is run once, at the end of phase 5.
- **Test labels are never read for anything but counts.** That covers notes, failures and
  descriptions. Reason: anything learned from test leaks into the design and inflates
  the final number. Dev notes are fair game.
- **No invoice text in committed files.** Labels and items stay in gitignored `eval/gold/`.
  PLAN, LOG and docs mention range names and counts only.
- **Gold set size:** proceeding with **155 dev / 153 test** labelled (of 250 / 250), decided
  13 Dec 2026. CIs will be wide, and we report them.
- **Altered doors get the base code plus `altered = true`** (decided 13 Dec 2026). This
  covers lines where an identifiable catalogue door was cut down, re-sized or re-lipped.
  It replaces "altered means NO_MATCH (bespoke_size)" in the guidelines and the
  judge_v1 prompt. `bespoke_size` stays only for made-to-measure doors with no
  identifiable base door. Reasons: the base door is what came out of stock, so it's what
  stock tracking and analytics need; it matches how the dev set was labelled in
  practice; and "code + altered flag" is a richer output than a blanket NO_MATCH.
- **External doors are out of scope and labelled `not_a_door`** (decided 13 Dec 2026),
  never `not_in_catalogue`. Reason: they're a separate product family that the catalogue
  doesn't aim to cover, so they shouldn't count as catalogue gaps.
- **A size the range isn't listed in is split by cause** (decided 13 Dec 2026). If the
  supplier sells that size, the label is `not_in_catalogue`, because it's a real gap. If
  the size looks like a typo or exists nowhere, the label is `too_vague`. Reason: this
  keeps the catalogue-gap count honest for catalogue v2.
- **Pairs and bi-folds: use the set's code if the supplier sells one, otherwise the single
  door** (decided 13 Dec 2026, labelling policy v3). LPD (81) and XL Joinery (40) list pairs
  and bi-folds as their own products, and pairs are listed at their combined width. Deanta
  has none, so "Deanta X pair 610 x 1981" is two single 610 doors and the label is the single
  door code. Reason: the user found that Deanta pairs and bi-folds have no listing and are
  sold as single leaves. The catalogue check showed LPD and XL do sell sets. This
  supersedes guideline rule 6 ("a single door is not a match for a pair") and the
  judge_v2 rule that "pair" rules out a single door.
- **Test labels are audited by model-independent checks** (decided 13 Dec 2026).
  Rule-based checks for the label-error types found on dev flag test items into the
  label app's re-check queue. Only counts are printed, and the user reviews each item.
  The checks use only the line, the label and the catalogue, never model predictions,
  and run on every test item. Reason: dev showed label errors from the label app's
  search blind spot and missed supplier alternatives. Fixing test labels only where a
  model disagrees would bias the final score upwards.
- **A product missing from catalogue v1 can't be a ✔ or ≈** (decided 14 Dec 2026). When
  the right product exists but v1 lacks it (e.g. a size or glazed variant the supplier
  sells), label the closest equivalent catalogue code as unsure if one fits, and record
  the gap for catalogue v2. Reason: v1 is frozen so labels and metrics stay comparable.
- **Top-k is "acceptable" at every k** (decided 14 Dec 2026): the labelled code or a ≈
  alternative counts, for top-1, top-3 and top-20 alike; strict values stay in
  metrics.json. Reason: strict top-3 next to acceptable top-1 let top-3 read below top-1.
- **The default stays b5 with judge_v4, no range list** (decided 14 Dec 2026). The range
  list left top-1 unchanged on a 30-line sample but changed 4 picks (vs ~5% run-to-run
  noise), cut coverage from 50% to 30%, and costs 52% more. The rule-based and LLM
  altered flags are within one line of each other on 5 lines: neither replaces the other.

## Status
- [x] Phase 0: repo hygiene, tooling, CI, PII guard, history purge
- [x] Phase 1: catalogue v1 (3,822 variants), gold sample, labelling app and guidelines
- [x] Phase 1: labelling, stopped at 155 dev / 153 test
- [ ] Phase 1: blind re-label of 50 items for agreement (≥ 1 week after labelling)
- [x] Phase 2: metrics, eval runner, baselines B0–B2, v1 classifier audit
- [x] Phase 2: labelling policy v2 (altered flag, external doors), applied to the
      schema, app, guidelines and labels
- [x] Phase 2: labelling policy v3 (pairs and bi-folds), applied to the guidelines,
      retrieval, judge prompt and labels
- [x] Phase 2: leaderboard v0 published to `docs/results.md` (13 Dec 2026)
- [x] Phase 3: size and line parser, PII scrubber, exact-code path, hybrid retrieval
- [x] Phase 3: exit check on the larger dev set. Recall@20 = 96.7% (target ≥ 95%)
- [x] Phase 4: LLM client, cache, budget guard, extract and judge prompts, b4/b5 matchers
- [x] Phase 4: first paid run (b4, b5 on dev; $0.075) and leaderboard v1 with cost and
      latency columns (13 Dec 2026)
- [x] Phase 4: judge prompt iteration, judge_v4 chosen (13 Dec 2026)
- [x] Phase 4: test-label audit (checks from dev label errors) before phase 5; dev and
      test re-check queues cleared (14 Dec 2026)
- [x] Phase 4: ablations: consistent top-k, judge variance (8 of 155 picks change across
      3 runs), range list in the prompt, altered flag rules vs LLM (14 Dec 2026)
- [ ] Phase 4: local-model judge row (qwen2.5:3b, all 155 dev lines; overnight run)
- [ ] Phase 5: calibration, thresholds, one-time test run
- [ ] Phase 6: FastAPI service, UI, batch backfill, Docker
- [ ] Phase 7: CPU fine-tuning and retraining loop
- [ ] Phase 8: monitoring, drift test, write-up
- [ ] Pre-publication checklist (`docs/03_plan.md` §6)

## Open questions from the labelling notes (dev only)
These need a decision (via `/replan` where they change the plan):
1. ~~Altered doors~~: resolved 13 Dec 2026, base code + altered flag (see Decisions).
2. ~~External doors~~: resolved 13 Dec 2026, not_a_door (see Decisions).
   ~~Size the range doesn't come in~~: resolved 13 Dec 2026, split by cause (see Decisions).
3. **Catalogue gaps.** 26 of 155 dev lines are not_in_catalogue after policies v2 and v3
   (it was 43, but external doors moved to not_a_door and typo sizes to too_vague).
   Recurring groups: JB Kind ranges, FD30 plywood / paint-grade blanks, LPD legacy or
   missing variants, and Deanta missing variants. These feed catalogue v2. The user also
   found, during the 14 Dec audit, LPD products that exist but v1 lacks: the
   non-fire Black Ash Laminate Vancouver 5P at 762 (LAMBLAVAN30) and a glazed Oak
   Eindhoven at 686 (EINOAKGL27).
4. **Generic "any FD30" lines** (with or without a vision panel) are too_vague today. Should
   the system return a category-level answer for these instead of NO_MATCH?

## Next task
**Local-judge row, then phase 5 calibration.**
Current default: b5 with judge_v4 on dev (n=155: 96 match, 59 NO_MATCH): 95.8% top-1 /
95.8% top-3 / 99.0% top-20 (all acceptable), **51.0% coverage at 98% precision**, NO_MATCH
F1 87.4%, $0.60 per 1k lines, about 4 s/line. The judge's own noise: across 3 runs, 8 of
155 picks change; top-1 ranges 93.8 to 95.8 and coverage 51.0 to 52.3. See the LOG.md
entry of 2026-12-14 (ablations).
1. Local-judge row. The user runs it on a quiet machine (overnight), in their own
   terminal: `uv run python -m resolver.eval.ablations --only local_judge` (all 155 dev
   lines, the user's call on 14 Dec 2026: up to ~5 h at ~2 min/line; Ollama must be
   running). Every answer is cached as it arrives, so a stopped run resumes by re-running
   the same command. If the log shows fallbacks, re-run it (failed lines aren't cached).
   Then publish from the cache:
   `uv run python -m resolver.eval.ablations --publish`. Add one LOG line with its top-1,
   picks changed vs b5 and ms/line.
2. Phase 5 (`docs/03_plan.md`): calibrate the b5 score on dev (the judge gives only 3
   confidence levels plus NONE, so start from a reliability table per level, then decide
   whether isotonic or extra features are needed, e.g. capping "high" when two suppliers
   sell the range). Plot the precision–coverage curve; choose τ_assign (≥98% precision)
   and τ_review. Use the variance runs (`rerun1`, `rerun2` cache tags) to show how far
   the chosen threshold's coverage moves between runs.
3. Do **not** run test yet: the one-time test run is its own task, after the threshold is
   frozen and committed.

Done when:
1. The local-judge row is in `docs/results.md` (or LOG.md says why not).
2. Calibrated scores, the reliability table and the precision–coverage curve exist for dev,
   with τ_assign and τ_review chosen and recorded in PLAN.md Decisions with reasons.
3. Coverage at τ_assign is reported with its spread across the 3 judge runs.
4. `uv run pytest` passes. Budget: $0.10 (calibration should replay the cache at $0).

Gotchas:
- **The venv is damaged.** The label app held `.venv` open during `uv add httpx`, which
  half-removed the editable install. `uv sync` then failed with "Access is denied" on
  `*.dist-info\licenses` folders, with no venv process running. Everything still imports
  with `PYTHONPATH=src` and `uv run --no-sync`. Fix first: close the label app, then
  `uv sync`; if it is still denied, reboot, or delete `.venv` and run `uv sync` (the lock
  file rebuilds it).
- Spend is $0.486 of the $4 cap ($1 per run); the ablations task spent $0.153. The Anthropic
  Console is ground truth (one ~$0.0004 call from the first paid run isn't in the ledger).
- Coverage at 98% hangs on single lines, and the judge's own noise moves 8 picks per run.
  Phase 5 must not trust "high" alone; and a threshold change worth less than ~5% of
  lines is noise.
- 0 errors in 79 assigned dev lines means precision is about 96% or better, not "100%".
  Dev is optimistic: the prompt was tuned on dev and labels were fixed where it disagreed.
- Cache tags: `LLMJudgeMatcher(cache_tag=...)` re-asks the judge without touching the
  default answers. `rerun1` and `rerun2` exist for judge_v4 on all dev lines.
- The local judge (qwen2.5:3b, Ollama) needs ~2.2 GB free RAM. With ~0.7 GB free it swapped
  (126 s/line), and Claude Code killed background runs for low memory. Its 5-line timing
  check changed 4 of 5 picks vs Haiku.
- judge_v2 and judge_v4 prompt files and schemas must not change (cached answers). Prompt
  examples must be synthetic. Haiku 5.5 thinking counts toward `max_tokens` (2048; don't
  lower it).
- Publish the leaderboard with `uv run python -m resolver.eval.run --system all --with-llm
  --publish`; it keeps the ablations section, which `resolver.eval.ablations --publish`
  rewrites.
- No test labels or test notes are read. Dev only. `resolver.gold.recheck --split test`
  prints counts only and refuses `--show`; keep it that way.
- The Streamlit label app doesn't reload changes in `src/`, so restart it after editing
  `resolver.*`.
