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
