# Learning loop: design (phase 7)

_Status: **approved** by the user, 24 Dec 2026; pairs built the same day (section 3). First
fine-tuned bi-encoder: **not promoted** (section 8)._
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
