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

## Status
- [x] Phase 0: repo hygiene, tooling, CI, PII guard, history purge
- [x] Phase 1: catalogue v1 (3,822 variants), gold sample, labelling app and guidelines
- [x] Phase 1: labelling, stopped at 155 dev / 153 test
- [ ] Phase 1: blind re-label of 50 items for agreement (≥ 1 week after labelling)
- [x] Phase 2: metrics, eval runner, baselines B0–B2, v1 classifier audit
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
1. **Altered doors.** The guidelines say "altered / cut down" means NO_MATCH (bespoke_size).
   Several dev labels instead assign the base door, where the door was specified and then
   cut down. Pick one policy, then make the labels consistent. A possible richer output is
   "base code + altered flag".
2. **External doors and "size not in the range".** The guidelines file these as not_a_door
   and bespoke_size, but many labels use not_in_catalogue.
3. **Catalogue gaps.** 43 of 155 dev lines are not_in_catalogue. Recurring groups: external
   doors, JB Kind ranges, FD30 plywood / paint-grade blanks, LPD legacy or missing variants,
   Deanta missing variants, pairs and bi-folds. These feed catalogue v2.
4. **Generic "any FD30" lines** (with or without a vision panel) are too_vague today. Should
   the system return a category-level answer for these instead of NO_MATCH?

## Next task
**Settle the labelling policy, fix the dev labels to match, and publish leaderboard v0.**
1. Decide open questions 1 and 2 with the user. Update `eval/LABELLING_GUIDELINES.md`.
2. Re-label the affected **dev** items in the app. The app appends a newer record and the
   last one wins. Test items are re-labelled by the user without Claude reading them.
3. Run `uv run python -m resolver.eval.run --system all --publish` and commit
   `docs/results.md`.

Done when: the guidelines state one rule for altered, external and missing-size lines; dev
labels follow it; `docs/results.md` holds leaderboard v0 for B0–B3 with CIs; tests pass.

After that: the first paid run of b4 / b5 on dev (needs `ANTHROPIC_API_KEY`, expected to
cost under $0.20).
