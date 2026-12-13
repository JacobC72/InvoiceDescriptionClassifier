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

## Status
- [x] Phase 0: repo hygiene, tooling, CI, PII guard, history purge
- [x] Phase 1: catalogue v1 (3,822 variants), gold sample, labelling app and guidelines
- [x] Phase 1: labelling, stopped at 155 dev / 153 test
- [ ] Phase 1: blind re-label of 50 items for agreement (≥ 1 week after labelling)
- [x] Phase 2: metrics, eval runner, baselines B0–B2, v1 classifier audit
- [ ] Phase 2: labelling policy v2 (altered flag, external doors), applied to the
      schema, app, guidelines and labels
- [ ] Phase 2: leaderboard v0 published to `docs/results.md`
- [x] Phase 3: size and line parser, PII scrubber, exact-code path, hybrid retrieval
- [x] Phase 3: exit check on the larger dev set. Recall@20 = 96.7% (target ≥ 95%)
- [x] Phase 4: LLM client, cache, budget guard, extract and judge prompts, b4/b5 matchers
- [ ] Phase 4: first paid run, prompt iteration, ablations, leaderboard v1
- [ ] Phase 5: calibration, thresholds, one-time test run
- [ ] Phase 6: FastAPI service, UI, batch backfill, Docker
- [ ] Phase 7: CPU fine-tuning and retraining loop
- [ ] Phase 8: monitoring, drift test, write-up
- [ ] Pre-publication checklist (`docs/03_plan.md` §6)

## Open questions from the labelling notes (dev only)
These need a decision (via `/replan` where they change the plan):
1. ~~Altered doors~~: resolved 13 Dec 2026, base code + altered flag (see Decisions).
2. ~~External doors~~: resolved 13 Dec 2026, not_a_door (see Decisions).
   **Still open: "size the range doesn't come in".** The guidelines say bespoke_size, but
   the labels use not_in_catalogue. Some of these sizes exist on supplier sites and are
   missing from catalogue v1 (a real gap); others look like typos. Proposal: use
   not_in_catalogue when the supplier sells that size, and too_vague when the size looks
   like a typo.
3. **Catalogue gaps.** 43 of 155 dev lines are not_in_catalogue. Recurring groups: external
   doors, JB Kind ranges, FD30 plywood / paint-grade blanks, LPD legacy or missing variants,
   Deanta missing variants, pairs and bi-folds. These feed catalogue v2.
4. **Generic "any FD30" lines** (with or without a vision panel) are too_vague today. Should
   the system return a category-level answer for these instead of NO_MATCH?

## Next task
**Apply labelling policy v2, re-label, and publish leaderboard v0.**
1. Get the user's call on the open "size the range doesn't come in" question.
2. Update `eval/LABELLING_GUIDELINES.md` with the altered, external and missing-size rules,
   with an example for each.
3. Add `altered: bool = False` to `GoldLabel`. Old records default to False. Add a
   checkbox to `tools/label_app.py` and test both.
4. Add a **re-check queue** to the label app. It filters a split to items that may need a
   new label: the parser's bespoke flag, labels of bespoke_size or not_in_catalogue, and
   the external-door signal. The user works through it for dev and for test. **Claude
   never prints or reads test descriptions or notes**: it builds the filter, and the user
   runs it.
5. Replace `prompts/judge_v1.md` with `judge_v2`: altered doors pick the base door, and
   the judge also reports `altered`. Bump `PROMPT_VERSION`. Make the matching changes in
   `extract` if needed. Update the fake-API tests.
6. Eval: count altered lines as matches on their base code, and add an altered-flag
   precision/recall row and an `altered` slice.
7. Run `uv run python -m resolver.eval.run --system all --publish` and commit
   `docs/results.md`.

Done when:
1. The guidelines give one rule each for altered, external and missing-size lines.
2. The schema, app, judge prompt and eval all support `altered`, with tests.
3. The user has worked through both re-check queues.
4. `docs/results.md` holds leaderboard v0 for B0–B3 with CIs.
5. `uv run pytest` passes.

After that: the first paid run of b4 / b5 on dev (needs `ANTHROPIC_API_KEY`, expected to
cost under $0.20).
