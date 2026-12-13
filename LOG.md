# LOG

## 2026-10-14 · Phases 0–4 (backfilled from git history)
Did: Restructured v1 into `legacy/` and purged invoice PII from git history. Built packaging,
CI and the PII guard (phase 0). Built catalogue v1, the gold sampler and the labelling app
(phase 1), then the eval harness, baselines B0–B2 and the v1 classifier audit (phase 2).
Added the size and line parser, PII scrubber and hybrid retrieval (phase 3), and the
budget-guarded LLM extraction and judge with fake-API tests (phase 4 infrastructure).
Decided: CPU only; LLM core with a £10 cap; synthetic Deanta keys; catalogue v1 frozen;
embeddings kept only as an ablation (they hurt top-1 within size gates).
Next: label more of the gold set; parser numbers were tuned on 20 dev lines and need
re-checking.

## 2026-11-27 · Labelling (backfilled from label timestamps)
Did: The user labelled the gold set up to 155 dev / 153 test unique items.
Decided: —
Next: check the Phase 3 numbers on the larger dev set.

## 2026-12-13 · Project setup recap + dev re-check
Did: Added PLAN.md and LOG.md (the project predates the convention). Re-ran the free
baselines on 155 dev items:
B1 v1 matcher top1 69.2 / top3 79.1 / top20 89.0;
B2 BM25 58.2 / 78.0 / 91.2;
B3 hybrid no-dense 82.4 / 86.8 / 96.7;
B3 hybrid + dense 74.7 / 85.7 / 97.8.
Phase 3 exit (Recall@20 ≥ 95%) holds. No-dense stays the best top-1, and dense still hurts
it. Read the dev labelling notes; recurring themes are recorded as open questions in PLAN.md.
Decided: proceed with 155 / 153 labels; test notes are never read (leakage).
Next: settle the labelling policy (altered / external / missing size), fix the dev labels,
publish leaderboard v0.

## 2026-12-13 · Replan: labelling policy v2 (altered flag, external doors out of scope)
Did: No code. Impact check: the guidelines' "altered means bespoke_size" rule and
judge_v1's "NONE if altered" rule are superseded. Rework is needed in the `GoldLabel`
schema, the label app, the guidelines, the judge prompt (v2) and the eval scoring.
Retrieval already uses the ordered size. No paid LLM calls had been made, so nothing is
lost.
Decided: altered doors with an identifiable base door get the base code plus
`altered=true`; bespoke_size is kept for made-to-measure only. External doors are
not_a_door. The label app gets a re-check queue so test items can be re-labelled without
Claude reading them.
Next: the missing-size rule (user's call), then implement policy v2 and publish
leaderboard v0.

## 2026-12-13 · Labelling policy v2: implementation
Did: Added the missing-size rule (split by cause; user's call). Updated the guidelines
(altered doors, NO_MATCH reasons, re-check queue). Added `GoldLabel.altered` (old records
default to False) and `POLICY_V2_DATE`. Added `ParsedSizes.made_to_measure` and an
`.altered` property. Built a re-check queue (`resolver.gold.recheck`) with sidebar buttons
in the label app, plus an Altered checkbox and validation. Moved prompts to `extract_v2`
(new `made_to_measure` field) and `judge_v2` (altered means the base door). LLM matchers
expose `predict_altered`. The eval scores altered P/R/F1 on match lines, adds a
`match_altered` slice, and the leaderboard gets an Altered F1 column. Fixed a bug the
tests found: "made to fit" was treated as bespoke, and now "made to" needs a size after
it. Verified: 178 passed, 3 xfailed; ruff and mypy clean; b3 no-dense dev numbers
unchanged (82.4 / 86.8 / 96.7).
Decided: the altered flag comes from extraction, not the judge. The judge picks a code,
and extraction already reads the alteration, so adding it to the judge would duplicate
the judgement.
Next: the user works through the re-check queues (dev 51, test 59), then publishes
leaderboard v0.

## 2026-12-13 · Replan: labelling policy v3 (pairs and bi-folds)
Did: No code. The user finished both v2 re-check queues and pushed to GitHub. The user
reported that pairs and bi-folds have no separate listing. Checking catalogue v1 showed
that holds for Deanta (0), but LPD (62 pairs, 19 bi-folds) and XL Joinery (14, 26) sell
them as their own coded products, with pairs listed at combined width. Impact: guideline
rule 6 and judge_v2's pair rule are superseded. Retrieval gives single doors −2 on pair
lines, which goes against Deanta labels. A pair/bifold re-check queue is needed.
Decided: use the supplier's pair or bi-fold code when one exists for that range and size;
otherwise use the single door code (two doors on a line is quantity).
Next: implement v3, then the user works through the v3 queue, then leaderboard v0.

## 2026-12-13 · Labelling policy v3: implementation
Did: Rewrote guidelines rule 6 for pairs and bi-folds. Retrieval now penalises only a
*different* set type on pair/bifold lines, not single doors. Updated judge_v2 in place
(it has never been sent, so there's no cache to invalidate). The re-check queue has
per-policy dates (`POLICY_V3_DATE`) and a pair/bifold reason. Added tests: Deanta pair
at leaf size → single, LPD pair at combined width → pair code, bifold → bifold code,
plus the queue. Verified: 182 passed, 3 xfailed; ruff and mypy clean. b3 no-dense dev is
82.8 / 87.1 / 96.8, which includes the user's v2 re-labels.
Decided: —
Next: the user works through the v3 queue (dev 7, test 6), then leaderboard v0.

## 2026-12-13 · Leaderboard v0
Did: The user worked through the v3 queue; both queues are empty. Wexford confirms the
rule: LPD sells only single Wexford doors, so a Wexford bi-fold line is single doors.
Published `docs/results.md` (dev, n=155): hybrid no-dense 81.9% top-1 [73.2, 89.4] /
86.2% top-3 / 95.7% top-20; hybrid + dense 74.5 / 85.1 / 96.8; BM25 58.5 / 78.7 / 91.5;
v1 matcher 69.1 / 78.7 / 88.3; rule-based altered F1 75.0%. The `publish` text no
longer says "labelling in progress", and it now explains that NO_MATCH F1 is the
"always NO_MATCH" value while coverage is 0%. Dev outcomes are now: 94 match (5
altered), 26 not_in_catalogue, 20 too_vague, 11 not_a_door, 4 bespoke_size.
Tests: 182 passed, 3 xfailed.
Decided: none.
Next: the first paid run of b4 and b5 on dev, then leaderboard v1 with cost columns.
