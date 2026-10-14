# 02 — Research & Approaches (v2)

How a modern ML / AI-engineering team would approach "messy invoice line → product code".

---

## 1. Reframe the problem

This is **not text classification**. It is **entity resolution / product linking** against
a catalogue:

- The label space is the catalogue, potentially thousands of SKUs. It changes whenever a
  supplier adds a range, and most SKUs have few or no historical examples.
  A fixed-class classifier can't cope with that.
- "None of the above" is a valid and important answer (bespoke items, external doors,
  paint, restocking fees).
- The output is a product code, and the code brings the official description with it.
  A **wrong code is worse than no code**: it silently decrements the wrong stock item and
  corrupts the analytics. So the system must know when it doesn't know. Every line ends in
  one of three outcomes:
  - **ASSIGN:** confident, so the code is written with no human check.
  - **REVIEW:** plausible candidates, so a person picks from the top 3 (one click).
  - **NO_MATCH:** bespoke or altered item, product not in the catalogue, or not a product.

  The v1 matcher has no such boundary. It always returns its top candidate, even at score 20.

The standard industry shape is a **retrieve → match → escalate** funnel: cheap
high-recall candidate generation, a precise matcher, and escalation of uncertain cases to an
LLM or a human. Recall at the retrieval stage caps the whole system's recall.

## 2. Characteristics of this data that drive design

| Observation | Design implication |
|---|---|
| Median description is 5 words; heavy jargon (`pcp`, `sss`, `np`, `csk pozi`, `fd30`, `prefin`) | Abbreviation dictionary and normaliser. Off-the-shelf embeddings won't know `pcp` = polished chrome plate |
| Dimensions carry most of the identity (`686 x 1981`, `30 x 78`, `2'6`, `33"`) and use mixed units | **Deterministic parser** (regex is the *right* tool here) → canonical mm, used as hard or soft filters |
| Range names are typo'd (`agustus`, `belise`/`belize`, `perfinished`) | Fuzzy or character-n-gram matching still earns its place in hybrid retrieval |
| Lines bundle several products ("oak door with 3 hinges and a latch") | The schema must allow **multi-product lines** / kits |
| 8,039 unique descriptions out of 9,739 lines, with many exact repeats | **Cache** on normalised text. A large share of production traffic costs nothing |
| Non-product lines (delivery, fitting, fees) | Route these to service codes before matching |
| Descriptions sometimes contain customer addresses | **PII scrubbing** before any third-party LLM call |
| Bespoke and altered doors ("cut down to 1220", "altered to 1840 high"); 119 of 1,906 door lines have no catalogue size | NO_MATCH is a real class and must be evaluated, not treated as an error |
| Small catalogue (v1 scrape: 4,081 door variants across 3 suppliers) | "Put the whole catalogue in the prompt" is a legitimate **strong baseline** with prompt caching. Retrieval matters when you scale or care about cost/latency |

## 3. Candidate approaches

Ordered from simplest to most sophisticated. Each becomes a row in the evaluation leaderboard.

| ID | Approach | Pros | Cons |
|----|----------|------|------|
| **B0** | Exact supplier-code lookup (staff occasionally type codes) | Near-certain when it fires, free | Tiny coverage: abstains on almost everything |
| **B1** | **The existing v1 matcher** (`ProductMatcher/src/match.py`): size blocking ±10 mm → fire filter → `rapidfuzz` with hand-set penalties | Already built; rule-based size blocking is precise | Hand-tuned weights, no NONE threshold, score isn't a probability, doors only |
| **B2** | BM25 over catalogue text (with normaliser) | Strong lexical baseline, cheap | Misses synonyms and abbreviations not in the dictionary |
| **B3** | Off-the-shelf dense embeddings (e.g. Qwen3-Embedding-0.6B, BGE-M3) | Handles paraphrase | Weak on numbers and jargon; dimensions get blurred |
| **B4** | **Hybrid retrieval** (BM25 + dense, RRF fusion) + attribute filters from the parser | Best recall per £ | Adds a fusion parameter and filter logic |
| **B5** | B4 + **cross-encoder reranker** (bge-reranker-v2-m3 / Qwen3-Reranker-0.6B) | Big top-1 gain, runs locally, returns a score | Needs fine-tuning on (description, SKU) pairs to really shine |
| **B6** | **LLM structured extraction** → attribute-constrained lookup | Turns free text into `{supplier, range, finish, glazing, w, h, t, fire_rating}` validated against catalogue enums. Interpretable and debuggable per field | Per-call cost and latency; needs schema design |
| **B7** | **LLM judge over top-k candidates** with an explicit `NONE` option | Best precision on hard cases; gives a reason string | Most expensive; must be calibrated |
| **B8** | LLM with the full catalogue in context | Very simple, strong if the catalogue is small | Doesn't scale; cost grows with catalogue size |
| **B9** | **Distilled** fine-tuned bi-encoder + cross-encoder, trained on LLM-teacher labels and human feedback | Cheap, fast, private, no API at inference | Needs the labelled set and a retraining pipeline |

**Recommended design (CPU + about £10 of API): rule-based parser + B6 LLM extraction → B4
hybrid retrieval → B5 small cross-encoder → calibrated three-way decision, with B7 LLM judge
on the REVIEW slice.** Every component still has to beat the version without it on the
leaderboard. B9 (CPU fine-tuning of the small models) is the next lever. Every number in that sentence
should be justified with data from the evaluation harness. Don't assume it.

## 4. Target architecture

```
                ┌──────────────────────────── offline ────────────────────────────┐
supplier price  │  Catalogue builder ─► canonical products table (SKU + attributes)│
lists / sites ─►│        └─► search text ─► BM25 index + vector index (versioned)  │
                └──────────────────────────────────────────────────────────────────┘
invoice line
   │
   ▼
[1] Normalise   lowercase, unicode, abbreviation expansion, PII scrub
   │            dimension/qty parser → canonical mm  (deterministic, unit-tested)
   ▼
[2] Cache hit? ── yes ─► return cached decision
   │ no
   ▼
[3] Route       service line (delivery/fitting/fee) │ product line │ multi-product kit
   │            (v1 TF-IDF SVM is a perfectly good router: cheap, about 97%)
   ▼
[4] Extract     LLM → JSON schema (Pydantic), enums constrained to catalogue values,
   │            merged with the rule-based parser (rules win on dimensions)
   │            fallback: parser-only if the LLM fails, times out, or the budget is spent
   ▼
[5] Retrieve    hybrid BM25 + dense, attribute filters/boosts → top-20 candidates
   ▼
[6] Rerank      cross-encoder scores → calibrated p(match) for each candidate
   ▼
[7] Decide      p ≥ τ_assign             → ASSIGN code (official description follows)
   │            τ_review ≤ p < τ_assign → REVIEW: top-3 for a person (+ LLM judge first if ambiguous)
   │            otherwise               → NO_MATCH: bespoke / not in catalogue / "new product?" flag
   ▼
[8] Log         request, candidates, scores, decision, versions → feedback store
   │
   ▼
human accept / correct  ──►  labelled pairs  ──►  retrain reranker/embedder (B9)
```

**Missing attributes are unknown, not mismatches.** Messy lines omit most attributes, so the
pipeline must infer them, never require them:
- *Extraction* returns `null` for anything unstated. The LLM schema makes every attribute
  optional, and the prompt forbids guessing values that aren't in the text.
- *Retrieval* hard-filters only on attributes that **are** stated and reliable (size, an
  explicit "FD30"). Unstated ones don't filter at all, so every variant stays a candidate.
- *Derived attributes* need no inference: thickness is uniquely determined by size and fire
  rating in 99.7% of catalogue variants.
- *Defaults* encode trade conventions for unstated attributes (not fire rated, solid, single
  door) as **soft priors** in the reranker/judge, not filters. They come from the data (how
  often the default is right on gold dev) rather than v1's hand-set penalties.
- *Genuine ambiguity* (most often finish/colour: about a quarter of range+size combinations
  come in more than one finish) shows up as several candidates with similar scores, so the
  line goes to REVIEW with the top 3 rather than being guessed. The gold labels' ≈
  alternatives mark exactly these lines, so this behaviour can be tested.

**Why not just report accuracy?** Plain accuracy forces a code onto every line and hides
the trade-off that matters to the business. You can always be more correct by assigning
fewer codes automatically and sending more to review. So report the two together:

- **Precision of ASSIGN:** of the codes written with no human check, the % that are correct.
- **Coverage:** the % of lines that get ASSIGN at all.

τ_assign is set on held-out data so that precision of ASSIGN ≥ 98%. The headline is then,
for example, *"70% of door lines are coded automatically, 98% of those are correct; 22% go to
review; 8% are NO_MATCH"*. The v1 matcher in effect runs at 100% coverage with unknown
precision.

## 5. Evaluation strategy (the main gap in v1)

1. **Gold set.** Hand-label 400–600 real lines with SKU or `NONE` (and attribute values).
   Stratify by category and supplier. Split **by time** (older invoices for dev, newest for
   test) to measure generalisation to new products. Never generate eval data synthetically.
   Synthetic data is for training only.
2. **Label quality.** Re-label a random 50 after a week to measure intra-annotator agreement.
   Record ambiguous cases in a guideline document.
3. **Metrics by stage.**
   - Normaliser: parser unit tests (exact-match on dimensions).
   - Extraction: per-field accuracy, and the rate of invalid or hallucinated enum values.
   - Retrieval: Recall@1/5/20 and MRR. **Recall@20 caps everything downstream.**
   - End-to-end: top-1 / top-3 accuracy, **coverage at 98% ASSIGN precision**, NO_MATCH F1,
     calibration (ECE / reliability diagram).
   - Ops: p50/p95 latency, £ per 1,000 lines, cache hit rate.
   - Slices: supplier, category, description length, seen vs unseen range.
4. **Error analysis loop.** Every run writes a failure table. Each failure is tagged
   (parser / retrieval miss / rerank / catalogue gap / label error) so you can see which stage
   to improve next.
5. **Regression gate in CI.** A small frozen subset runs on every PR, and the build fails if a
   headline metric drops beyond a tolerance. LLM prompts are versioned files, so prompt changes
   are code changes and get evaluated the same way.

## 6. ML-production / AI-engineering concerns

| Concern | Approach |
|---|---|
| Reproducibility | `pyproject.toml` + `uv` lockfile; config with `pydantic-settings`; seeds; data and catalogue versions hashed and logged |
| Experiment tracking | Keep MLflow: one run per eval, logging params, metrics, the failure table, and prompt version |
| Versioning | Every response carries `pipeline_version`, `catalogue_version`, `model_ids`, `prompt_version` |
| Serving | FastAPI `POST /v1/resolve` (batch of lines), `POST /v1/feedback`, `GET /healthz`; models loaded at startup; Pydantic request and response schemas |
| Batch | CLI to backfill all historical invoices → Parquet/DuckDB → analytics notebook/dashboard ("white vs oak") |
| Robustness | LLM timeout/retry/circuit-breaker; degrade to retrieval-only; validate structured outputs; temperature 0 |
| Cost / latency | Cache, route service lines early, LLM only on escalation, prompt caching for the catalogue, later distil to local models |
| Observability | Structured logs + traces per request (OpenTelemetry, or Langfuse for LLM spans); dashboards for ASSIGN / REVIEW / NO_MATCH rates, reviewer override rate, confidence distribution, unknown-token rate, LLM cost |
| Drift | Track the out-of-vocabulary range-name rate and the confidence distribution over time. A rising NO_MATCH rate signals catalogue gaps (a new supplier range) |
| Feedback loop | Codes chosen in REVIEW become positives and corrections become hard negatives for reranker fine-tuning (MultipleNegativesRankingLoss / cross-encoder BCE) |
| Privacy | PII scrub before external calls; raw data never committed; data card documenting provenance; option to run fully local (Ollama + open-weights models) |
| Quality | `ruff`, `mypy`, `pytest`, pre-commit, GitHub Actions; Docker image; Makefile entry points |

## 7. Model choices (to be decided by evaluation, not up front)

**Constraints:** CPU only, and a **hard £10 cap on API spend for the whole project**. The
LLM is a core component, used for structured extraction and as the judge on ambiguous
cases. Every stage around it runs on CPU, and the pipeline degrades gracefully to
retrieval + reranker if the LLM is unavailable or the budget is spent.

- **Embeddings (CPU):** small models only. Start with `bge-small-en-v1.5` / `all-MiniLM-L6-v2`,
  with `Qwen3-Embedding-0.6B` as the largest that's comfortable on CPU. The catalogue is
  about 4k rows, so it embeds in a few minutes and is cached to disk. Check the live MTEB
  leaderboard before choosing, since blog rankings disagree.
- **Reranker (CPU):** a small cross-encoder (`cross-encoder/ms-marco-MiniLM-L-6-v2`,
  `bge-reranker-base`) over top-20 candidates. That's tens of milliseconds per line on CPU.
  `bge-reranker-v2-m3` / Qwen3-Reranker are challengers only if CPU latency allows.
- **Fine-tuning on CPU is feasible at this scale.** MiniLM-sized bi-encoders and
  cross-encoders on a few thousand (description, product) pairs train in minutes to an hour.
  Larger models or LLM fine-tuning can move to rented GPUs (e.g. Vast.ai) later.
- **LLM (core): Claude Haiku 5.5 (`claude-haiku-5-5`)** through the Anthropic API (prepaid
  credits, billed separately from the Claude subscription).
  - *Extraction:* free text → Pydantic schema with enums constrained to catalogue values.
  - *Judge:* picks from the top-k candidates or returns NONE, only on the REVIEW slice.
  - *Cost control:* a disk cache keyed on (normalised line, prompt version, model), so each
    unique line is paid for once per prompt version. A **budget guard** logs token cost per
    call and refuses calls once spend reaches a set cap (e.g. £3 per run, £8 total). Batch
    API and prompt caching for the fixed system prompt.
  - *Scale:* about 2k unique door lines × a few hundred tokens each is pennies per full pass.
    Most of the £10 is headroom for prompt iteration.
  - *Development time:* Claude Code (subscription) for labelling help and failure review, at
    no extra cost.
  - *Free comparison:* a small local model through Ollama on CPU as an ablation ("hosted vs
    local LLM").
- **Index:** the catalogue is small, so use in-memory numpy/FAISS or LanceDB. A vector-DB
  server would be over-engineering here, and saying so is a good point to make in interview.

## 8. Sources

- Retrieve–match–escalate product linking with distilled cross-encoders (arXiv 2608.25037, details unverified): https://arxiv.org/pdf/2608.25037
- Q2K multi-agent SKU mapping: https://arxiv.org/pdf/2509.01182v2
- LLMs for entity matching / product matching: https://link.springer.com/article/10.1007/s44163-024-00159-8, https://ceur-ws.org/Vol-3931/paper4.pdf
- DoorDash product knowledge graph (LLM attribute extraction for entity resolution): https://hub.athina.ai/doordashs-approach-to-building-a-product-knowledge-graph
- Snowflake entity-resolution quickstart (embedding-threshold baseline): https://quickstarts.snowflake.com/guide/getting-started-with-entity-resolution-retail-product-classification-for-aggregated-insights
- Online similarity learning with feedback for invoice line matching: https://arxiv.org/pdf/2001.00288
- Rule-first, ML-for-remainder line matching (patent US11551464): https://patents.google.com/patent/US11551464
- Embedding/reranker landscape 2026 (secondary sources; verify against MTEB): https://blog.premai.io/best-embedding-models-for-rag-2026-ranked-by-mteb-score-cost-and-self-hosting, https://futureagi.com/blog/best-rerankers-for-rag-2026/
