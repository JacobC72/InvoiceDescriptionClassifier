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
- [ ] Phase 4: prompt iteration, ablations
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
   missing variants, and Deanta missing variants. These feed catalogue v2.
4. **Generic "any FD30" lines** (with or without a vision panel) are too_vague today. Should
   the system return a category-level answer for these instead of NO_MATCH?

## Next task
**Judge prompt iteration (judge_v3) on dev, aimed at the first paid run's failure groups.**
Leaderboard v1 (dev, after the label corrections): b5 is 92.5% top-1 / 94.6% top-3,
$0.48 per 1k lines; b4 is 89.2 / 92.5 at $0.18. Of b5's 7 misses on the 93 match lines,
4 are judge errors. On the 62 NO_MATCH lines the judge picked a code 19 times (2 at high
confidence), and that is what blocks 98% precision. See the LOG.md entries of
2026-12-13 for the groups.
1. Re-run b5 first, so the baseline is today's (free from the cache).
2. Write `judge_v3` with a new `PROMPT_VERSION`. Targets:
   - Choosing NONE on bi-fold lines: under policy v3, a Deanta bi-fold is single doors.
   - Choosing NONE when the right code is in the shortlist with a stated colour or finish.
   - Picking a code on NO_MATCH lines, especially not_a_door and not_in_catalogue.
   - Telling LPD and Deanta apart when both sell the range.
   Keep extraction at `extract_v2`, so only judge calls cost money (about $0.05 a run).
3. Each iteration is one b5 run. Stop after at most 4 paid iterations, and keep the best
   by top-1 *and* by the count of NO_MATCH lines with a high-confidence pick.
4. Report b5 before and after with CIs. With n=93 match lines, one line is about 1.1
   points, so say plainly when a change is within noise.

Done when:
1. judge_v3 (or later) has run on all 155 dev items with 0 fallbacks, and its spend is in
   LOG.md (budget for this task: $0.30).
2. `docs/results.md` has the new b5 row, plus the judge_v2 row kept for comparison.
3. LOG.md lists what changed in the prompt and the effect on each failure group.
4. `uv run pytest` passes.

Gotchas:
- Spend so far is $0.075 of the $4 cap ($1 per run). The Anthropic Console is ground
  truth: one call that crashed in the first attempt (about $0.0004) is missing from the
  ledger. That bug is fixed.
- Haiku 5.5 thinks adaptively, and thinking tokens count toward `max_tokens`. Both
  prompts use 2048 now. Don't lower it.
- Re-runs are free (SQLite cache). Cost and latency in `docs/results.md` are replayed
  from the cache, so they're stable across re-runs. Publish with
  `uv run python -m resolver.eval.run --system all --with-llm --publish`.
- The b4/b5 altered F1 (72.7%) is slightly below the rule-based flag (75.0%), on only 5
  altered dev lines. That's noise-level, but worth a look in the ablations task.
- No test labels or test notes are read. Dev only.
- The label app's catalogue search under-ranks LPD "Pre Finished" products when a line
  says "prefinished", and it searches the whole multi-line text. No other dev label was
  affected. Test can't be audited without reading it, so this is a known risk there.
- The Streamlit label app doesn't reload changes in `src/`, so restart it after editing
  `resolver.*`.
