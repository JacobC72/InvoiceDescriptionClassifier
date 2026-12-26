# Results

<!-- headline: written by resolver.eval.final -->

## Headline: the one-time test run (phase 5)

**56.9% of door lines coded automatically at 93.1% precision (exact 95% lower bound 86.8%), 12.4% sent to review with the top 3, 82.7% NO_MATCH F1, £0.46 per 1,000 lines.**

_Test split, 153 door lines (96 with a code, 57 without), from the newest invoices: repeated texts counted once, sampled with a minimum per v1-score group so hard lines are included. Run once on 2026-12-24 with b5 (`judge_v4`) and the decision policy frozen on dev on 15 Dec 2026 (`DEFAULT_POLICY`: ASSIGN on the judge's medium or high pick, REVIEW vs NO_MATCH on the retrieval score). Nothing was fitted or changed on test. £ at $1 = £0.80._

| | Test | 95% CI | Dev (default run) |
|---|--:|--:|--:|
| ASSIGN: coded automatically (coverage) | 56.9% | [49.0%, 64.7%] | 50.3% |
| Precision of ASSIGN | 93.1% | [87.4%, 97.8%] | 100.0% |
| REVIEW: top 3 to a person | 12.4% | — | 16.1% |
| NO_MATCH F1 | 82.7% | [74.2%, 89.5%] | 86.5% |
| Top-1 (lines with a code) | 94.8% | [90.2%, 98.9%] | 95.8% |
| Top-3 | 95.8% | [91.5%, 99.0%] | 95.8% |
| Top-20 | 97.9% | [94.7%, 100.0%] | 99.0% |
| Wrong ASSIGNs | 6 of 87 | — | 0 of 78 |
| Precision, exact 95% lower bound | 86.8% | — | 96.2% |
| REVIEW lines fixable from the top 3 | 8 of 19 | — | 13 of 25 |
| Lines with a code lost to NO_MATCH | 4 | — | 4 |
| $ / 1k lines | 0.569 | — | 0.595 |
| ms / line | 3,770 | — | 3,878 |
| v1 product matcher (no threshold, no review step): coverage / precision | 88.2% / 52.6% | [44.4%, 61.5%] | 83.2% / 51.2% |

Precision on test is 93.1%, below the 98% target: 6 of 87 assigned lines got a wrong code, where dev had 0 of 78. Dev is expected to look better than test. The judge prompt was tuned on dev, and dev labels were corrected where the model disagreed (test labels were audited only by model-independent checks). On dev, ASSIGN coverage across the three judge runs was 50.3% to 51.6%. With about 150 lines per split, one line is 0.7 points, so read the intervals, not the second digit.

<!-- /headline -->

<!-- notes: hand-written, kept when this file is regenerated -->

## Against the targets

The targets were set in [`03_plan.md`](03_plan.md) before any v2 model was built.

| Target | Test result | |
|---|--:|---|
| At least 98% of assigned codes correct | 93.1% | **missed** |
| At least 60% of door lines coded automatically | 56.9% | **missed** |
| NO_MATCH F1 at least 85% | 82.7% | **missed** |
| Top-3 accuracy at least 95% | 95.8% | met |
| p95 latency under 3 s with the LLM | mean 3.8 s | p95 not measured; the mean is already over |

The result stands as published. Any fix aimed at the 6 wrong codes would be tuned on dev, measured
on test, and then confirmed on fresh lines, because the test result is what prompted it.

## Which version each number describes

`policy_v1` is the decision policy frozen on dev on 15 Dec 2026. `policy_v2` is v1 plus the
missing-range check, added on 26 Dec 2026 after the drift test. **The service runs `policy_v2`,
which hasn't been measured on test.**

| Result | Split | Decision policy |
|---|---|---|
| Headline and targets above | test | `policy_v1` |
| [Calibration](calibration.md) | dev | `policy_v1` |
| Leaderboard and ablations below | dev | none: a threshold is fitted per system for 98% precision |
| [Learning loop](learning_loop.md) | dev | none: it compares retrieval rankings |
| [Drift test](drift_test.md) | unlabelled 2022 lines | `policy_v2`, with `policy_v1` alongside for the held-out lines |

That is also why coverage for the same system on dev is 50.3% in the headline table and 51.0% in
the leaderboard: the first uses the frozen policy, the second a fitted threshold.

On dev, `policy_v2` blocks no correct code in any of the three judge runs, so it doesn't improve
the dev score either. It is protection against a case dev doesn't contain.

## Later results in short

**Calibration (dev, [details](calibration.md)).** The judge's high and medium picks were wrong once in
237 answers over three runs of the same 155 lines, so there was nothing for a calibration curve to
learn. The policy is two thresholds: assign on medium or high, and when the judge picks nothing, use
the retrieval score to choose between REVIEW and NO_MATCH. Dev was too optimistic: 0 of 78 wrong
there, 6 of 87 on test.

**Learning loop (dev, [details](learning_loop.md)): nothing was promoted.** Each candidate had to beat
the rules-only retriever's 83 of 96 correct first picks by a sign test at p ≤ 0.05.

| Candidate | Correct first picks | Fixed / broken | p | Outcome |
|---|--:|--:|--:|---|
| Off-the-shelf MiniLM embeddings | 76 | 2 / 9 | 0.994 | rejected |
| MiniLM fine-tuned on weak labels | 82 | 0 / 1 | 1.000 | rejected |
| Fine-tuned MiniLM + learned fusion | 87 | 5 / 1 | 0.109 | rejected |

Learned fusion looks promising, but six changed lines can't rule out luck. It needs new labelled
lines, not a looser gate.

**Drift ([details](drift_test.md)).** With the largest range (Ely) removed from the catalogue, NO_MATCH
rose from 35.6% to 63.1% on the same 236 lines, so the gap is easy to see. But 14 of the 82 Ely lines
got **a confident code for a different door**, which the rates alone would hide. The extraction had
already reported the missing range on all 14, and `policy_v2` now uses that to send them to REVIEW.
The check was designed after seeing those 14 lines, so this shows it works as intended, not how it
would do on another range.

<!-- /notes -->

## Leaderboard (dev)

_Generated by `resolver.eval.run --publish` on 2026-12-14. Gold labels: **308 of 500** sampled items labelled; small sample, so read the confidence intervals._

Dev split. ASSIGN threshold chosen on dev for ≥98% precision. Top-k counts a hit if the labelled product **or** a labeller's ≈ alternative is in the first k (acceptable), for every k.

| System | Top-1 | 95% CI | Top-3 | Top-20 | Coverage @98% | Precision | NO_MATCH F1 | Altered F1 | ms/line | $ / 1k lines |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| `b0_exact_code` | 0.0% | [0.0%, 0.0%] | 0.0% | 0.0% | 0.0% | n/a | 55.1% | 75.0% | 0.27 | 0.000 |
| `b1_v1_matcher` | 68.8% | [59.4%, 77.6%] | 78.1% | 88.5% | 0.0% | n/a | 55.1% | 75.0% | 52.22 | 0.000 |
| `b2_bm25` | 59.4% | [49.5%, 69.3%] | 80.2% | 90.6% | 0.0% | n/a | 55.1% | 75.0% | 21.57 | 0.000 |
| `b3_hybrid_no_dense` | 86.5% | [79.1%, 93.0%] | 88.5% | 96.9% | 0.0% | n/a | 55.1% | 75.0% | 44.68 | 0.000 |
| `b3_hybrid` | 77.1% | [68.7%, 85.6%] | 87.5% | 97.9% | 0.0% | n/a | 55.1% | 75.0% | 79.07 | 0.000 |
| `b4_llm_extract` | 89.6% | [83.3%, 95.7%] | 92.7% | 99.0% | 0.0% | n/a | 55.1% | 72.7% | 1912.67 | 0.182 |
| `b5_llm_judge` | 95.8% | [91.3%, 99.0%] | 95.8% | 99.0% | 51.0% | 100.0% | 87.4% | 72.7% | 3905.68 | 0.595 |
| `b5_llm_judge_v2` | 92.7% | [87.6%, 97.0%] | 94.8% | 99.0% | 0.0% | n/a | 55.1% | 72.7% | 4156.96 | 0.477 |

Until 14 Dec 2026 top-3 and top-20 were strict (labelled product only) while top-1
was acceptable, so top-3 could read below top-1. Strict values are still in each
run's metrics.json (`top{k}_strict`).

Coverage = share of all dev lines coded automatically. 0% coverage means the system
never reaches 98% precision on dev at any threshold, so the safe policy assigns nothing
and every line goes to REVIEW / NO_MATCH. In that case NO_MATCH F1 is just the score of
answering NO_MATCH for every line, so equal values there don't mean equal abstention.
Calibrated thresholds (phase 5) are what make coverage and NO_MATCH F1 comparable.

Altered F1 = the altered flag (a stock door cut down or re-sized; labelling policy v2)
on lines that have a code. B0-B3 share the rule-based flag; LLM systems add their own.

Cost and latency are per unique dev line, as if nothing were cached: each cached answer
carries the cost and API time of the call that produced it. So b5 includes the
extraction calls it shares with b4. LLM rows use Claude Haiku 5.5 at list prices
(first-party API) and calls made one at a time; B0-B3 run locally at no API cost.

`b5_llm_judge` uses the current judge prompt (`judge_v4`). Rows named
`b5_llm_judge_vN` are other judge prompts on the same extraction, kept for
comparison. With 96 match lines, one line is about 1.0 points of top-1, and the
judge's answers vary between runs (see Ablations), so treat one-line differences
as noise.

<!-- ablations: written by resolver.eval.ablations -->

## Ablations (phase 4)

_Generated by `resolver.eval.ablations --publish`. Dev only; each variant is compared with the default b5 on the same lines._

| System | What changes | Lines | Top-1 | Coverage @98% | NO_MATCH F1 | Changed vs b5 (choice / confidence) | Fallbacks | ms/line | $ / 1k lines |
|---|---|--:|--:|--:|--:|--:|--:|--:|--:|
| `b5_llm_judge` | default (judge_v4) | 155 | 95.8% | 51.0% | 87.4% | — | 0 | 3,871 | 0.595 |
| `b5_llm_judge (rerun 1)` | `judge_v4` asked again, cache bypassed | 155 | 94.8% | 52.3% | 88.7% | 6 / 11 | 0 | 5,820 | 0.605 |
| `b5_llm_judge (rerun 2)` | `judge_v4` asked again, cache bypassed | 155 | 93.8% | 51.0% | 87.4% | 6 / 14 | 0 | 4,346 | 0.605 |
| `b5_llm_judge (same 30 lines)` | default, on this sample | 30 | 95.2% | 50.0% | 75.0% | — | 0 | 4,109 | 0.615 |
| `b5_llm_judge_v4_ranges` | `judge_v4` + all catalogue range names in the prompt | 30 | 95.2% | 30.0% | 60.0% | 4 / 4 | 0 | 4,169 | 0.933 |
| `b5_local_judge (qwen2.5:3b)` | judge = qwen2.5:3b (Q4, Ollama, CPU); Haiku extraction | 155 | 84.4% | 0.0% | 55.1% | 72 / 26 | 0 | 55,920 | 0.182 |

Coverage and NO_MATCH F1 use a threshold fitted on the rows' own lines, so on a
30-line sample they are only a rough guide. "Changed vs b5" counts lines where the
judge picked another code (or NONE instead of a code, or the reverse), then lines with
the same pick at another confidence.

### Run-to-run variance

Across 3 runs of `judge_v4` on 155 dev lines (same extraction, same candidates), the judge's pick changed on **8** lines and only its confidence on 18 more. A gap between two systems smaller than this is noise.

### Altered flag: rules vs LLM

| Altered flag | Precision | Recall | F1 | Altered lines |
|---|--:|--:|--:|--:|
| rule-based (regex on sizes and wording) | 100.0% | 60.0% | 75.0% | 5 |
| LLM extraction (b4/b5) | 66.7% | 80.0% | 72.7% | 5 |

The two flags disagree on 3 match lines.
