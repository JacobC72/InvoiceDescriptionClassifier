# Learning loop: design (phase 7)

_Status: **approved** by the user, 24 Dec 2026; pairs built the same day (section 3). Fine-tuned
bi-encoder (section 8) and learned fusion (section 10): **not promoted**. The loop runs as one
command (section 11)._
_Counts only; no invoice text._

Goal: fine-tune a small model on CPU, and build a retrain → gate → promote loop that can say
"no". A measured "no gain" is a valid result.

## 1. Where there is room to improve

Correct code (or a labelled alternative) in the first k, on the 96 dev lines with a code:

| System | Top-1 | Top-3 | Top-5 | Top-10 | Top-20 |
|---|--:|--:|--:|--:|--:|
| b3, rules only, no dense (today's fallback) | 83 | 85 | 86 | 90 | 93 |
| b3 + off-the-shelf embeddings | 74 | 84 | 87 | 92 | 94 |
| b4, LLM extraction, no dense (feeds the judge) | 86 | 89 | 91 | 94 | 95 |

- The judge sees the top 10, which already holds the code on 94 of 96 lines. So a better
  retriever can add **at most 2 lines** to the full pipeline (b5), less than the judge's own
  run-to-run noise (8 of 155 picks). This phase shouldn't promise a better b5.
- The room is in the **rules-only path** (13 lines at top-1), which answers whenever the LLM
  is down or the budget is spent, and in the **shortlist**: with the code reliably in the
  top 5, the judge could read 5 candidates instead of 10 and cost less.

## 2. What gets fine-tuned

**First: a bi-encoder** (MiniLM size) in the dense slot `HybridMatcher` already has. Catalogue
vectors are computed once, so a line costs one short embedding. Off-the-shelf embeddings
raise top-10 but cost 9 lines at top-1, which is the kind of domain gap fine-tuning targets.

**Second, only if the first leaves room: a cross-encoder** that reorders the top 20, trained
on the same pairs. It's more accurate per pair but runs 20 times per line.

One side effect: a dense score changes the fused retrieval score, and τ_review (0.0328) is
set on that score. Promoting a bi-encoder into the full pipeline therefore needs τ_review
re-chosen on dev, as a new policy version. A reranker that only reorders doesn't.

torch goes in its own `learn` dependency group. The service would load an ONNX export through
onnxruntime, which it already has, so the Docker image doesn't gain torch.

## 3. Training data

Non-gold door lines from the backfill: 1,508 unique texts, of which 868 are ASSIGN (320 high,
551 medium confidence; a few texts have both), covering 432 codes and 115 ranges.

| Option | For | Against |
|---|---|---|
| A. k-fold over dev | clean labels | only 96 positives; dev stops being an independent check, and every fold's model differs from the one shipped |
| **B. Weak labels + reviewer feedback; dev only evaluates (recommended)** | about 4 times more data; dev stays clean; it's how the loop would run in production | labels carry the pipeline's errors |
| C. B plus dev | most data | no clean set left to gate on except test, which must not choose between candidates |

Rules for option B:
1. **Only invoices up to 31 Oct 2023**, the end of the dev period: 718 of the 868. The other
   150 fall in the test period, and training on them would break the time split.
2. **No gold text, and no near-copies.** Gold items (dev and test, labelled or not) are
   already excluded by normalised text. That isn't enough: 53 of the 718 are ≥ 90% similar to
   a test item and 98 to a dev item (20 to both). Those are dropped too, and
   so is any line with the same wording as a gold line once sizes are removed (found while
   building: sizes are stripped before embedding, so the model would see identical input). Test items are read
   for their text only, never their labels.
3. **Cap each range at 40 texts.** One range is 23% of the weak labels. **Built: 405 distinct
   examples over 99 ranges, 3 hard negatives each (1,215 triples)**, `resolver.learn.pairs`.
4. **Hard negatives:** same size, different range name (a range sold by two suppliers counts
   as one range, because either may be right).
5. **Sizes are left out of the text**, as in retrieval today, since the size gate handles
   them. The 3,822 products then share 922 texts, so two products with the same text are
   never used as a positive and a negative, including inside a training batch.
6. **Reviewer feedback** with a chosen code outranks a weak label for the same text, and goes
   through rule 2. "None fits" gives no pair. There is no feedback yet.

## 4. Circularity

The weak labels are this pipeline's own picks, and v1's main flaw was scoring a model on labels
its own rules had made. So:
- Gains count **only on hand-labelled dev lines**. Agreement with weak labels is imitation,
  and is never reported as accuracy.
- The labels are imperfect: ASSIGN was right on 93.1% of test lines.
- They lean towards easy lines. Lines the judge declined give no pair, so the model never
  sees the cases the pipeline misses. Only reviewer feedback can fix that, which is the case
  for having the loop.
- Dev isn't perfectly neutral either: some dev labels were corrected where the judge disagreed.

## 5. Gate and promotion

A candidate is compared with the incumbent (today b3 without dense) on the same dev lines, at
$0, with cached extractions. It is promoted only if all of these hold:
1. **Rules-only top-1 improves, net, by a one-sided sign test at p ≤ 0.05** (for example 5
   lines fixed and 0 broken, or 7 and 1).
2. **b4 top-10 drops by no more than 1 line** (from 94 of 96), so the judge isn't starved.
3. **b4 top-5 doesn't drop** (from 91 of 96).

At most 4 candidate configurations are scored on dev, and all of them are reported. Epochs and
learning rate are chosen on a held-out slice of the weak labels, not on dev.

Promotion writes a manifest (data counts, model hash, dev numbers, date), and the matcher loads
whatever the manifest names. A rejected candidate leaves the incumbent in place. A retrain with
new feedback goes through the same gate. Moving a promoted model into b5 is a separate step: a
paid dev run (about $0.07, since extractions are cached), then τ_review.

Test is used only through the benchmark path (`resolver.eval.benchmark`, still to build), once
a version has been frozen on dev, with each use logged.

## 6. Resources

Measured on this laptop (4 cores, 7.6 GB RAM, about 1 GB free) with real training steps on
catalogue text, batch 16, about 12 seconds per model. Timings are rough.

| Model | s/step | Peak RAM (working set) | Peak committed memory |
|---|--:|--:|--:|
| **bi-encoder, all-MiniLM-L6-v2 (recommended)** | 1.25 | 1.1 GB | 1.8 GB |
| bi-encoder, bge-small-en-v1.5 (today's embedder) | 2.23 | 1.4 GB | 2.1 GB |
| cross-encoder, ms-marco-MiniLM-L6-v2 | 0.93 | 1.0 GB | 1.6 GB |

The training environment is 0.8 GB on disk. A smoke run on real pairs (`resolver.learn.train`,
299 triples, 20 steps, MiniLM) took **0.64 minutes and peaked at 1.1 GB working set, 1.7 GB
committed**, so the full 1,215 triples should take about 2.6 minutes per epoch. It fits, but
RAM is tight, so real training should save a checkpoint each epoch and be able to resume.
The loss fell from 0.67 to 0.11 (means of the first and last 5 steps) within one short pass. That
shows training works, not that the model is better; it may mean the negatives are easy. Because MiniLM isn't
today's embedder, its untuned version is scored too; otherwise a change of model could pass for
a gain from fine-tuning.

## 7. Decisions (approved 24 Dec 2026)

1. Training data: **B**, with the time cut-off and near-copy filter.
2. Model order: **bi-encoder first**, cross-encoder only if there's room left.
3. Gate: the three conditions in section 5.

## 8. Results: bi-encoder, first round (24 Dec 2026)

**Not promoted.** Two of the four dev configurations are used. Full counts are in
[`learning_gate.json`](learning_gate.json), written by `resolver.learn.gate`.

Correct code in the first k, on the 96 dev lines with a code (fixed / broken against today):

| Path | k | Today, no dense | MiniLM untuned | MiniLM fine-tuned |
|---|--:|--:|--:|--:|
| Rules only | **1** | **83** | **76** (+2 / -9) | **82** (+0 / -1) |
| Rules only | 5 | 86 | 89 (+4 / -1) | 89 (+3 / -0) |
| Rules only | 10 | 90 | 90 (+2 / -2) | 92 (+2 / -0) |
| Rules only | 20 | 93 | 95 (+2 / -0) | 96 (+3 / -0) |
| b4 (LLM extraction) | 1 | 86 | 80 (+3 / -9) | 88 (+2 / -0) |
| b4 | 5 | 91 | 93 (+2 / -0) | 93 (+2 / -0) |
| b4 | 10 | 94 | 95 (+1 / -0) | 94 (+0 / -0) |

| Gate condition | Untuned | Fine-tuned |
|---|---|---|
| Rules-only top-1 improves, p <= 0.05 | fail (p = 0.994) | fail (p = 1.000) |
| b4 top-10 loses at most 1 line | pass | pass |
| b4 top-5 doesn't drop | pass | pass |

- Fine-tuning recovered 6 of the 7 lines that adding untuned MiniLM costs at rules-only top-1,
  but none of the 13 lines today's system misses there became right.
- The small gains deeper in the list (2 or 3 lines) aren't what the gate tests, and are too few
  to claim.

**Choosing the checkpoint.** 344 examples for training (1,032 triples) and 61 held out, split by
wording. Each checkpoint ranked all products of the right size, with the embedding alone:

| Learning rate | Untuned | Epoch 1 | Epoch 2 | Epoch 3 | Epoch 4 |
|---|--:|--:|--:|--:|--:|
| 2e-5, MRR | 0.651 | **0.926** | 0.892 | 0.914 | 0.916 |
| 5e-5, MRR | 0.651 | 0.919 | 0.908 | 0.916 | 0.908 |

Everything after epoch 1 is within noise on 61 lines, while the training loss kept falling
(0.24 to 0.06). So more epochs aren't the lever; easy negatives are a possible cause, not a
tested one. These scores are agreement with weak labels (section 4), not accuracy.

An epoch took about 1.4 minutes and peaked at 1.2 GB working set.

## 9. Why rules-only top-1 didn't move (24 Dec 2026)

The 13 dev lines that rules-only top-1 misses, by what beat the right product:

| What ranked first instead | Lines |
|---|--:|
| A different range | 8 |
| Same range, but the fire rating differs (the line says "fd" with no number) | 2 |
| Same range name, another construction (laminate or not) | 1 |
| Same design, another panel count | 1 |
| Identical text, another size (the ordered size isn't in the catalogue) | 1 |

**The fine-tuned model is often right and gets outvoted.** Ranking the size- and fire-gated
products by itself, it puts the right text first on 8 of the 13. One of those is the
identical-text line, which no text model can settle, so 7 are clean. After fusion with the
lexical and attribute ranks, none of the 8 is first. On the other 5 it ranks the right text
2nd, 3rd, 5th, 7th and 8th.

- **Attribute ranks.** On 8 lines the right product has a worse attribute rank than the winner.
  Many products tie on the attribute score, so half a point cost 44 to 238 places on four of them, and
  fusion uses the place, not the score.
- **Panel counts.** Five lines state one, but `query_text` strips all digits, so neither the
  lexical nor the dense ranking sees it.
- **Reach.** The right product is in today's rules-only top 20 on 10 of the 13 lines.

## 10. Results: learned fusion (24 Dec 2026)

**Not promoted.** Three of the four dev configurations are used. The user chose this over harder
negatives, a cross-encoder or stopping, because it tests the cause found in section 9 directly.

`resolver.learn.fusion` learns one weight per signal, on the scores instead of the places: BM25
(divided by the line's best), the attribute score, and the fine-tuned model's similarity. It is
fitted on the 405 weak-label examples only. The chosen model was trained on most of them, so
the similarities used for fitting come from 5 copies, each trained without the fifth it scores.
Weights: words 6.18, attributes 1.16, similarity 9.44.

Cross-validated agreement with weak labels (not accuracy; ties count against):

| Combination | Top-1 | MRR |
|---|--:|--:|
| Rank fusion, no dense (today) | 0.765 | 0.836 |
| Rank fusion + fine-tuned model | 0.798 | 0.868 |
| **Learned weights** | **0.827** | **0.885** |

The gate, on the 96 dev lines (fixed / broken against today):

| Path | k | Today | Learned fusion |
|---|--:|--:|--:|
| Rules only | **1** | **83** | **87** (+5 / -1) |
| Rules only | 5 | 86 | 94 (+8 / -0) |
| Rules only | 10 | 90 | 94 (+4 / -0) |
| b4 (LLM extraction) | 1 | 86 | 91 (+5 / -0) |
| b4 | 5 | 91 | 94 (+3 / -0) |
| b4 | 10 | 94 | 94 (+0 / -0) |

| Gate condition | Result |
|---|---|
| Rules-only top-1 improves, p <= 0.05 | **fail** (p = 0.109) |
| b4 top-10 loses at most 1 line | pass |
| b4 top-5 doesn't drop | pass |

- The diagnosis held up in direction: the same model went from +0 / -1 to +5 / -1 at top-1 when
  only the way of combining it changed. Six changed lines are too few to rule out luck.
- The gains deeper in the list and on b4 weren't what the gate was set to test. Picking them
  now, after seeing them, would be choosing the test to fit the result. They are a reason to
  confirm on new labelled lines, not to promote.
- These dev lines also prompted the idea (section 9), so this dev result leans optimistic.

## 11. The loop as one command (24 Dec 2026)

    uv run --group learn python -u -m resolver.learn.promote

1. **Retrain.** `pairs`, `train` and `fusion` run as separate processes, so each frees its memory
   before the next starts. Finished epochs are kept, so a stopped run carries on when re-run. If
   the pairs have changed (new feedback), the models go in new folders and the old ones stay.
2. **Gate.** The conditions in section 5, on dev, at $0. A model that isn't in
   `learning_gate.json` is refused before anything is scored unless `--new-configuration` is
   given, so changed data can't use up a dev slot unnoticed.
3. **Promote, only on a pass.** The model is exported to ONNX. Two checks follow: no element of
   any vector may differ from torch by more than **1e-5** (synthetic text, up to and past the
   48-token limit), and the exported files must pass the gate themselves. The manifest is written
   last, in one move, so a failure or interruption at any point leaves the incumbent in place.

The manifest holds the data counts, the model and fusion names, every file's hash, the dev numbers
and the date. It sits with the ONNX file in `data/learn/promoted/` (gitignored, because the weights
can memorise invoice text). `resolver.retrieve.promoted` loads what it names, refuses files that
don't match their hashes, and gives today's b3 without dense when there is no manifest. After a
promotion, the promoted model is the one the next candidate has to beat.

**What a promotion doesn't change.** The service and the published b3, b4 and b5 rows keep today's
retrieval. τ_review was set on today's score, and learned fusion scores on another scale, so the
move into b5 still needs a paid dev run and a new τ_review (section 5). To score a promoted
retriever: `resolver.eval.run --system b3_promoted`.

**The real run (24 Dec 2026)** on configuration 3 ended in "not promoted": every step was reused,
the counts in section 10 came out the same, and today's system still scored 83 / 94 / 91. Nothing
has passed the gate, so the promote path has only been run on synthetic passes. The ONNX export was
checked on the real fine-tuned model: largest difference 1.6e-07.
