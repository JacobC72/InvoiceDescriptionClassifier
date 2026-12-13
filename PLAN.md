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
- [ ] Phase 4: test-label audit (checks from dev label errors) before phase 5
- [ ] Phase 4: ablations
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
**Test-label audit: re-check queue checks for the label-error types found on dev.**
Dev turned up 9 label errors (LOG.md 2026-12-13). Test was labelled with the same app,
so it probably has the same kinds. Claude never reads test items; code flags them, and
the user reviews.
1. In `resolver.gold.recheck`, add checks that use only the line text, the label and
   catalogue v1:
   - **Finish conflict:** the line states a finish (prefinished / unfinished / primed,
     in any spelling) and a labelled code has a different one.
   - **NO_MATCH with a catalogue hit:** a not_in_catalogue or too_vague label where the
     catalogue has a product of the named range at the stated size (±10 mm).
   - **Second supplier:** a match label where another supplier sells the same range at
     that size and finish, the line names no supplier, and that product isn't an ≈.
   - **Unstated fire rating:** a labelled code is fire-rated but the line says nothing
     about fire.
   Each flag gets a reason and an audit date (`AUDIT_V1_DATE`), so saving the label
   again clears it, as in the v2/v3 queue.
2. Run the checks on **dev** first. Claude may read dev flags: report how many are real
   label errors and how many are false alarms, and tune the checks on dev only.
3. Run on test, print counts per check only, and hand over to the user to work through
   "Next test re-check" in the app.
4. Re-publish dev (free from the cache).

Done when:
1. The checks are in `recheck.py`, with tests on synthetic lines.
2. Dev flags have been reviewed, with per-check counts of real errors and false alarms
   recorded in LOG.md.
3. Test flag counts are in LOG.md (counts only), and the user has cleared the test queue.
4. `uv run pytest` passes. No API spend.

## Queued after the next task
**Phase 4 ablations.**
Current default: b5 with judge_v4: 96.8% top-1, **51.0% coverage at 98% precision**
(79 lines assigned, 0 wrong), NO_MATCH F1 88.2%, $0.59 per 1k lines, about 4 s/line.
See the LOG.md entries of 2026-12-13.
1. Fix the metric quirk: top-3 / top-20 are strict while top-1 is acceptable, so top-3
   can read below top-1. Make them consistent (report both, or acceptable for all), and
   say so in `docs/results.md`.
2. Ablations, each a row in `docs/results.md` (`docs/03_plan.md` phase 4):
   - A local model as the judge instead of Haiku, CPU only (i5-10210U, 7.6 GB RAM, no
     GPU). Try a ~3B model at 4-bit, and time 5 lines before committing to all 155
     (expect tens of seconds per line). Report top-1, coverage, ms/line and $0.
   - The full catalogue range list in the judge prompt, on a sample of 30 dev lines only
     (cost check first).
   - Rule-based vs LLM altered flag (72.7% vs 75.0% F1 on 5 lines): report it, don't tune.
3. Measure the judge's run-to-run variance before reading anything into small gaps:
   re-run judge_v4 twice with the cache bypassed for that run (about $0.07 each), and
   report how many lines change.

Done when:
1. Top-k metrics are consistent, and the leaderboard is re-published.
2. The ablation rows are in `docs/results.md`, and LOG.md says which (if any) changes
   the default pipeline.
3. Run-to-run variance (lines changed across 3 judge_v4 runs) is recorded in LOG.md.
4. `uv run pytest` passes. Budget for this task: $0.40.

Gotchas:
- Spend so far is $0.332 of the $4 cap ($1 per run). The Anthropic Console is ground
  truth: one call that crashed in the first attempt (about $0.0004) is missing from the
  ledger. That bug is fixed.
- 0 errors in 79 assigned dev lines means precision is about 96% or better, not "100%".
  Dev is optimistic: the prompt was tuned on dev, and labels were fixed where the model
  disagreed.
- Coverage at 98% hangs on single lines: before the Montreal labels were fixed, one
  wrong high-confidence pick took it from about 20% to 0%. Phase 5 calibration should not
  trust the judge's "high" alone (e.g. cap confidence when two suppliers sell the range).
- judge_v2 stays as the frozen `b5_llm_judge_v2` row. Its file and schema must not change,
  or its cached answers stop matching. Prompt examples must be synthetic, never quoted
  from dev or test lines.
- Haiku 5.5 thinks adaptively, and thinking tokens count toward `max_tokens`. Both
  prompts use 2048 now. Don't lower it.
- Re-runs are free (SQLite cache). Cost and latency in `docs/results.md` are replayed
  from the cache, so they're stable across re-runs. Publish with
  `uv run python -m resolver.eval.run --system all --with-llm --publish`.
- The b4/b5 altered F1 (72.7%) is slightly below the rule-based flag (75.0%), on only 5
  altered dev lines. That's noise-level, but worth a look in the ablations task.
- No test labels or test notes are read. Dev only.
- The label app's catalogue search under-ranks LPD "Pre Finished" products when a line
  says "prefinished", and it searches the whole multi-line text (fixed in f6b0f5f).
  The test-label audit (next task) covers labels made before the fix.
- The Streamlit label app doesn't reload changes in `src/`, so restart it after editing
  `resolver.*`.
