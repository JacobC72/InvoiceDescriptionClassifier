# 03 — Project Approach & Implementation Plan (v2)

## 1. Project approach

### Goal
Ship **"Product Code Resolver"**: a service that turns a messy invoice line into a ranked
list of supplier product codes with calibrated confidence. It assigns the code (and with it
the official description) when confident, sends the top 3 to a person when unsure, and returns
NO_MATCH for bespoke or uncatalogued items. It also includes a batch path that backfills historical
invoices for analytics.

### Success criteria (to be confirmed once the baselines are measured)
| Metric | Target |
|---|---|
| Coverage: % of door lines coded automatically, with ≥98% of those codes correct | ≥ 60% |
| Top-3 accuracy (lines that have a catalogue code), so REVIEW is one click | ≥ 95% |
| NO_MATCH F1 (bespoke / uncatalogued lines) | ≥ 0.85 |
| p95 latency, single line, cache miss, CPU | < 300 ms without LLM / < 3 s with LLM stages |
| Cost | Whole project ≤ £10 API spend (hard-capped in code); report £ per 1,000 lines |
| Every number above beats the strongest baseline, with confidence intervals reported | — |

### Principles
1. **Evaluation first.** No model work until the gold set and harness exist.
2. **Baseline ladder.** Each added component must earn its place on the leaderboard.
3. **Rules where rules are right.** Dimension parsing stays deterministic and unit-tested.
4. **Know when you don't know.** Abstention and calibration are first-class features.
5. **Keep v1 as history.** Move both v1 projects into `legacy/` and use them as baselines:
   B0 is the keyword rules, and B1 is the ProductMatcher rapidfuzz matcher.
6. **Doors first.** That's where the catalogue and the v1 work are. Ironmongery comes later,
   once the door pipeline is proven. The product goal is every product on an invoice
   (recorded 24 Dec 2026): later stages cover ironmongery, door-adjacent products,
   fittings and charges, ordered by number of lines (PLAN.md Goal and Decisions).
7. **CPU only, ≤ £10 of API.** No GPU is available. The LLM (Claude Haiku via the API) is a
   core stage, protected by a cache and a hard budget guard, and the pipeline still works
   without it. GPU work is deferred to a later phase on rented hardware.
8. **Right-size the infrastructure.** No vector DB server or Kubernetes. Use Docker, FastAPI,
   in-memory index, DuckDB, and MLflow.

### Key dependency and risk: the catalogue
ProductMatcher already has scrapers and 4,081 cleaned door variants, but the cleaned files
dropped the product codes:

| Supplier | Codes | Action |
|---|---|---|
| XL Joinery | 623 / 623 | Carry the `SKU` column through cleaning |
| LPD | 2,241 / 2,291 | Join `Code` from `lpd_products_raw_old.csv`; fix the scraper so new scrapes keep it |
| Deanta | 0 / 1,167 | **Decided:** no public codes, so generate deterministic keys from attributes (`DEA-ELY-UNF-SOL-686x1981`) and document this in the data card |

Ironmongery (locks, handles, hinges: about half of all lines) has no catalogue. Keep it out of
scope for the core build and route those lines to NO_MATCH / category-only.

Other risks: small gold set gives wide CIs (report them); LLM cost and PII (scrub, cache,
local option); scope creep (phases below are timeboxed, and phase 7 is a stretch).

## 2. Target repo layout

```
.
├── pyproject.toml / uv.lock / Makefile / Dockerfile / docker-compose.yml
├── configs/                  # pydantic-settings defaults, thresholds, model ids
├── src/resolver/
│   ├── catalogue/            # schema.py (Product), build.py, search_text.py
│   ├── normalise/            # text.py, dimensions.py, abbreviations.yaml, pii.py
│   ├── route/                # router.py (wraps v1 TF-IDF SVM)
│   ├── extract/              # llm_extractor.py, prompts/extract_v1.md, schemas.py
│   ├── retrieve/             # bm25.py, dense.py, hybrid.py (RRF + filters)
│   ├── rerank/               # cross_encoder.py, llm_judge.py
│   ├── decide/               # calibration.py, policy.py
│   ├── pipeline.py           # orchestrates 1–8, returns Resolution
│   ├── cache.py
│   └── api/                  # app.py (FastAPI), models.py
├── eval/
│   ├── gold/                 # gold_dev.jsonl, gold_test.jsonl, guidelines.md (gitignored if PII)
│   ├── run_eval.py           # runs any pipeline config → metrics + failure table → MLflow
│   ├── metrics.py            # recall@k, MRR, precision–coverage, ECE, bootstrap CIs
│   └── baselines/            # b0_rules.py, b1_fuzzy.py, b2_bm25.py, ...
├── training/                 # distil_labels.py, finetune_embedder.py, finetune_reranker.py
├── tools/label_app.py        # small Streamlit labelling UI (or Argilla/Label Studio)
├── analytics/                # backfill.py → DuckDB; analysis notebook
├── tests/                    # unit (parser, schemas), integration (pipeline), API
├── legacy/
│   ├── classifier/           # v1 project A (this repo's src/, app/, notebooks/, reports/)
│   └── product_matcher/      # v1 project B (scrapers, cleaners, parser, matcher, notebooks)
└── docs/
```

## 3. Implementation plan

Estimates assume one person working part-time. Each phase ends with something demonstrable.

### Phase 0 — Repo hygiene (½–1 day)
- [x] Move v1 `src/`, `app/`, `notebooks/`, `reports/` into `legacy/classifier/`.
- [x] Copy `../ProductMatcher` code into `legacy/product_matcher/`. Its catalogue CSVs are public
      supplier data and are committed; its `final_labeled.csv` copy is not (invoice data).
- [x] Fix paths so both legacy pipelines run from any directory (script-relative paths;
      `legacy` is importable, e.g. `from legacy.product_matcher.src.match import ...`).
- [x] `pyproject.toml` + `uv.lock` (core deps, `legacy` extra, `dev` group); UTF-16 conda
      freeze deleted.
- [x] Untrack `*.pkl`, `__pycache__`; `.gitignore` covers invoice data, weights, `mlruns`, caches.
- [x] Remove `clusters.csv` and the model pickle from all git history (`git filter-repo`).
- [ ] Clear notebook outputs: deferred to the pre-publication checklist. The PII scan is
      clean, but the ProductMatcher notebooks print invoice descriptions (business data).
- [x] `ruff`, `mypy --strict` (v2 code), `pytest`, pre-commit (incl. PII guard), GitHub Actions.
- [x] Characterisation tests for the v1 parser (3 known failures pinned as strict xfails).
- [x] README with the problem statement, v1 summary, setup, and data policy.
- **Exit:** `uv run pytest` and CI pass; the PII guard blocks personal data at commit time and in CI.

### Phase 1 — Catalogue + gold set (3–5 days) ← most important phase
- [x] `Product` schema (`src/resolver/catalogue/schema.py`).
- [x] `catalogue/catalogue_v1.csv` (3,822 variants: 2,585 real supplier codes, 1,237
      generated keys) + `manifest.json` (sha256, load report) + `DATACARD.md`. CSV rather than
      parquet: small, diffable, reviewable in PRs. A test fails if the committed CSV is stale.
- [x] Code/size validation recovered from the code convention (width in inches or mm):
      51 misaligned LPD codes caught and replaced.
- [x] Baseline B1 adapter: the v1 matcher runs unchanged against the v2 catalogue
      (`src/resolver/baselines/v1_matcher.py`).
- [x] Gold sample (`resolver.gold.sample`): **500 items** (250 dev ≤ 31 Oct 2023 < 250 test),
      stratified by v1 score with ≥30 per stratum. Population is 2,288 door lines, *including
      382 fire-door lines that v1's keyword rules had filed under "Other"*.
- [x] `eval/LABELLING_GUIDELINES.md` and `tools/label_app.py` (v1 candidates + fuzzy
      search, multi-product and "≈ equally plausible" alternatives, NO_MATCH reasons,
      confidence).
- [ ] **Label the 500 items** (human). Then, at least a week later, blind re-label 50 for agreement.
- **Exit:** labelled gold dev/test, agreement score, catalogue coverage stat
  (% of door lines that have a true code).

### Phase 2 — Eval harness + baselines (2–3 days)
- [x] `resolver.eval.metrics`: top-k (strict / acceptable incl. ≈), MRR, precision–coverage
      curve, NO_MATCH P/R/F1, occurrence-weighted top-1, bootstrap CIs, slice tables.
- [x] `resolver.eval.run`: common `Matcher` interface; ASSIGN threshold chosen on **dev** and
      applied to test; test only with `--include-test`; failure table with outcome taxonomy
      (correct/wrong assign, assigned-a-NO_MATCH-line, held back, retrieval miss); optional
      MLflow logging (SQLite backend, `--group tracking`); `--publish` → `docs/results.md`.
- [x] Baselines: B0 exact supplier code, B1 **v1 ProductMatcher as-is**, B2 BM25.
- [x] v1 classifier re-evaluated honestly → `docs/v1_classifier_audit.md` (rules-only
      baseline, macro-F1, unseen-text subset, non-circular subset; BERT errors recovered from
      its saved artefact).
- [ ] Publish leaderboard v0 once dev labels are complete (`resolver.eval.run --publish`).
- **Exit:** leaderboard v0 in `docs/results.md`. Everything after this is measured against it.

### Phase 3 — Normaliser + hybrid retrieval (2–3 days)
- [x] Size parser (`resolver.normalise.dimensions`): any order, mm / inches / feet-inches,
      `1,981`, thickness, multi-door lines, loose sizes ("ely 686 1981"), non-standard
      cupboard sizes, width-only shorthand ("ely 26" = 2'6"), and bespoke detection that
      separates the *ordered* size from the *altered* one ("610 x 1981 altered to 1840",
      "640 x 1835 made out of 686 x 1981"). All three v1 failures fixed. Parses a size on
      1,439 / 1,530 dev lines (v1: 1,429, and v1 mostly read the altered size when they differed).
- [x] Line parser (`resolver.normalise.parse`): abbreviations mined from **dev-period lines
      only** (p/f, u/f, text, 0ak, col, 4 panel ↔ 4p ...); spelling correction onto the
      catalogue vocabulary with guards (same first letter, protected real words); fire,
      glazing, finish, door type, colour, material, external-door signal, code-like tokens.
      Unstated attributes stay `None`.
- [x] Exact-code fast path (inside the hybrid matcher).
- [x] PII scrubber (`resolver.normalise.pii`) for use before any LLM call.
- [x] Hybrid retrieval (`resolver.retrieve.hybrid`): size/fire gate (stated attributes only,
      fallback with halved scores when the gate empties) → RRF of BM25 + attribute agreement
      (with convention priors for unstated attributes) [+ optional CPU embeddings, fastembed
      `bge-small`].
- [x] Re-check on dev labels added after 14 Oct (see caveat). *13 Dec 2026, 155 dev items:
      hybrid no-dense top-1 82.4% / top-3 86.8% / top-20 96.7%; v1 matcher 69.2 / 79.1 / 89.0.
      Exit met.*
- **Exit:** Recall@20 ≥ 95% on dev.

  *Status 14 Oct 2026 (20 labelled dev lines with a product):*

  | System | Top-1 | Top-3 | Top-20 |
  |---|--:|--:|--:|
  | B1 v1 matcher | 70% | 70% | 85% |
  | B2 BM25 | 60% | 75% | 85% |
  | Hybrid + embeddings | 80% | 95% | 95% |
  | **Hybrid, no embeddings** | **90%** | **95%** | **100%** |

  **Caveat:** the parser fixes came from analysing failures on these same 20 lines, so these
  numbers are optimistic (tuned on dev). Treat dev lines labelled *after* this point as the
  real check, and test as the final one. Embeddings currently *hurt* top-1: within a size
  gate the catalogue has many near-identical titles (Oak Flush vs Oak Flush 20G, Vancouver vs
  Laminated Vancouver) and embedding similarity adds noise. They stay as an ablation, to be
  revisited with more labels (and as a fallback when the size gate fails).

### Phase 4 — LLM extraction, reranking, LLM judge (3–4 days)
- [x] `resolver.llm.client`: Anthropic SDK (`messages.create` with a JSON-schema
      `output_config.format`, validated into Pydantic *after* usage is recorded), Claude
      Haiku 5.5 at effort `low`, timeout + SDK retries, system-prompt caching, explicit
      handling of refusals / truncation / invalid JSON / missing credentials.
- [x] **Disk cache** (SQLite) keyed on model + prompt version + system + input + schema:
      re-runs are free; a prompt change re-queries only what changed.
- [x] **Budget guard**: persistent spend ledger; *worst-case* cost checked **before** every
      call against a project cap ($4 default, under the $5 prepaid credit) and a per-run cap
      ($1). `uv run python -m resolver.llm.spend` shows spend vs caps.
- [x] `prompts/extract_v1.md` + `DoorExtraction` schema; PII scrubbed before sending; merge
      policy: rules win on size / stated FD / codes, LLM fills unknowns and adds range-name,
      supplier, is-door, external and bespoke judgements. Few-shot examples are synthetic
      (no invoice text, no dev/test leakage).
- [x] LLM judge (`prompts/judge_v1.md`): choose among top-10 or NONE, with the choice
      constrained by a per-request enum of candidate codes; confidence → score.
- [x] Matchers `b4_llm_extract`, `b5_llm_judge`: **opt-in only** (never in a default run),
      fall back to rules-only on any LLM failure, and the eval report prints spend, cache
      hits, fallbacks and the last error.
- [x] Tests with a fake Messages API (no network, no spend): caching, both caps, refusal and
      truncation, PII scrubbing, merge policy, enum-constrained judge, graceful fallback.
- [x] **First paid run** (13 Dec 2026): `b4` and `b5` on dev, 0 fallbacks, $0.075. Found
      and fixed: Haiku 5.5's thinking counts toward `max_tokens` (now 2048), and a truncated
      reply crashed the run before its usage was recorded.
- [x] Iterate prompts on dev failures (13 Dec 2026): judge_v2 → v5 in 4 paid runs ($0.26);
      **judge_v4 chosen**: 95.7% top-1 (v2: 92.5%), and codes picked on NO_MATCH lines fell
      from 19 to 2. After the dev label corrections: 96.8% top-1 and 51% coverage at 98%
      precision (79 of 155 lines, 0 wrong). Leaderboard v1 has
      $ / 1k lines and latency columns that are cache-independent.
- [x] Ablations (14 Dec 2026, `resolver.eval.ablations`, rows in `docs/results.md`):
      top-k made "acceptable" at every k; judge run-to-run variance (8 of 155 picks change
      across 3 runs); catalogue range list in the judge prompt on 30 dev lines (top-1
      unchanged, coverage 50% → 30%, +52% cost: not adopted); altered flag rules vs LLM
      (75.0% vs 72.7% F1 on 5 lines: noise). Default stays b5 / judge_v4.
- [ ] Local judge (qwen2.5:3b via Ollama, CPU) on all 155 dev lines: ~2 min/line here, so
      it runs overnight; 5-line check changed 4 of 5 picks vs Haiku.
- [ ] Batch API pre-fill for large runs (50% cheaper) if spend ever matters.
- (Cross-encoder reranker: deferred. Retrieval top-20 is already ~100% on dev; judge first.)
- **Exit:** leaderboard v1 with $ and latency columns; chosen default pipeline. Labelling
  stopped at 155 dev / 153 test (decided 13 Dec 2026); proceed with these.

### Phase 5 — Calibration & decision policy (1–2 days)
- [x] Calibration on dev (15 Dec 2026): a reliability table with exact bounds instead of
      temperature/isotonic scaling, because the judge has 3 levels and ~no errors on dev
      (`docs/calibration.md`).
- [x] Precision–coverage curve; τ_assign (medium or high) and τ_review (retrieval score on
      NONE) chosen and frozen in `resolver.decide.policy`.
- [x] Final **one-time** run on `gold_test` (24 Dec 2026, `resolver.eval.final`): 56.9%
      coded automatically at 93.1% precision (98% target missed), 12.4% to review, NO_MATCH
      F1 82.7%, £0.46 / 1k lines; v1 coded 88.2% at 52.6%. See `docs/results.md`.
- **Exit:** headline result: "X% of door lines coded automatically at 98% precision (v1: 100%
  at P%), Y% top-3 for review, Z NO_MATCH F1, £/1k lines".

### Phase 6 — Service, batch, packaging (2–3 days)
- [x] FastAPI `POST /v1/resolve` (batch), `POST /v1/feedback`, `GET /healthz`, versions in
      every response; load models at startup; graceful LLM fallback.
- [x] Simple UI (adapt the v1 HTML form) showing candidates, confidence, matched attributes.
- [x] `resolver.analytics.backfill` → DuckDB (`data/backfill.duckdb`) → notebook
      (`notebooks/backfill_analytics.ipynb`) answering the original business questions.
- [x] Dockerfile (multi-stage, CPU), docker-compose; CI builds the image and runs a service
      smoke test (`scripts/docker_smoke.sh`). The gold set is private (gitignored), so CI
      can't run the eval itself; the eval gate stays a local step before promotion (phase 7).
- **Exit:** `docker compose up` → working demo; CI regression gate is active.

### Phase 7 — Learning loop (CPU fine-tuning) (3–4 days)
- [x] Training pairs (24 Dec 2026, `resolver.learn.pairs`; design in
      `docs/learning_loop.md`): early-period pipeline ASSIGNs as weak labels plus reviewer
      feedback, with hard negatives (same size, different range). Dev only evaluates.
- [x] Bi-encoder (24 Dec 2026): fine-tuned and **not promoted** (rules-only top-1 83 -> 82 of 96).
- [x] Learned fusion of the word, attribute and embedding scores (24 Dec 2026): **not promoted**
      (rules-only top-1 83 -> 87, p = 0.109).
- [ ] Fine-tune a MiniLM-sized bi-encoder (MNRL) and cross-encoder **on CPU**. At a few thousand
      pairs this is minutes to an hour.
- [x] Feedback endpoint data → retrain script; promotion rule ("only promote if the regression
      gate passes"): `resolver.learn.promote` (24 Dec 2026). Before/after is in
      `docs/learning_loop.md`; nothing has been promoted, so the leaderboard has no new row.
- **Exit:** a measured gain (or not) from domain fine-tuning, plus a retraining loop that works.

### Phase 9 — Future (needs a small GPU budget, e.g. Vast.ai)
- Fine-tune larger embedders/rerankers (Qwen3-0.6B/4B class) or a small LLM for extraction;
  distil from an LLM teacher over all historical lines.

### Catalogue roadmap (decided 14 Oct 2026: v1 frozen for this evaluation)
Catalogue v1 stays frozen so gold labels and metrics are comparable. Expansion is planned
as separate versions, each with its own before/after numbers:
- **v2 doors:** LPD legacy ranges and codes found while labelling (Miami, Majestic
  `MAJOAK33`, London Glazed `WFLONG30`, ...), JB Kind, Deanta pairs / bi-folds (trade portal
  or manual entry), optionally external doors as a separate scope.
- **v3 ironmongery:** hinges, locks, latches, handles (about half of all invoice lines).
  Needs new scrapers, an attribute schema per product family (finish, size, pack quantity),
  and router-level separation from doors.
- **Process for each version:** bump `CATALOGUE_VERSION`. Re-queue gold items labelled
  `not_in_catalogue` for review (labels store the catalogue hash they were made against).
  Report coverage and accuracy before and after.

### Phase 8 — Monitoring & write-up (1–2 days)
- [x] Structured logging + tracing; a metrics page (ASSIGN / REVIEW / NO_MATCH rates,
      reviewer override rate, confidence histogram, cost): `resolver.serve.monitor`, `/metrics`
      (25 Dec 2026). One record per line with cost and timing; no separate tracing system.
- [x] Simulated drift test: hold out one supplier range, add it later, and show the
      NO_MATCH spike and recovery after the catalogue update (26 Dec 2026, `docs/drift_test.md`).
- [x] `docs/results.md` final; README architecture diagram; a "v1 → v2: what I learned" section
      (26 Dec 2026).

**Total:** about 18–25 days of focused work for phases 0–8, all on CPU at about £0. Phase 9
is future work.

## 4. Interview mapping

| Interview question | Evidence in v2 |
|---|---|
| "How did you evaluate it?" | Gold set, time split, bootstrap CIs, precision–coverage, failure taxonomy |
| "Why not just use an LLM?" | B8 full-catalogue baseline vs pipeline on accuracy, cost, and latency |
| "How do you handle uncertainty?" | Calibration plus three-way decision policy |
| "How would this run in production?" | API, batch, Docker, CI gate, versioning, monitoring, fallbacks |
| "What happens when products change?" | Catalogue versioning, NO_MATCH drift signal, retrain loop |
| "What was wrong with v1?" | `docs/01_current_state.md` §3.3 and §4.3: circular labels, leakage, BERT ≈ SVM; matcher with no ground truth, no NO_MATCH threshold, page rather than code |

## 5. Decisions (14 Oct 2026)
1. **Deanta codes:** no public codes exist (and they'd be arbitrary anyway), so use
   deterministic keys built from attributes.
2. **Compute and budget:** CPU only. The LLM stays in as a core component (AI-engineering
   focus): Claude Haiku through the API, with a **hard £10 project cap**. Prepaid credits with
   auto-reload off, plus a budget guard in code. Claude Code (subscription) for
   development-time help.
3. **Scope:** phases 0–8 on CPU. GPU work (phase 9) is deferred until there's a small
   Vast.ai budget.
4. **Visibility:** private at first, **public as a portfolio project since 26 Dec 2026**, once the
   pre-publication checklist below had passed.

## 6. Pre-publication checklist
- [x] No raw invoice data in the repo **or in its git history** (`git log --all -- data/` is
      empty; otherwise rewrite history with `git filter-repo` before making it public).
  *Done 14 Oct 2026: `notebooks/clusters.csv` (street addresses) and
  `app/model/invoice_classifier.pkl` (a street name in its TF-IDF vocabulary) were removed
  from all history with `git filter-repo`. A full history scan is clean. Before going public,
  delete and recreate the GitHub repo (or ask GitHub support to purge cached views), because
  GitHub can keep old commits reachable by hash after a force-push.*
  *Rewritten 26 Dec 2026 (the user's choice over a fresh one-commit repo): a separate copy keeps every
  commit, with invoice lines reworded or marked `[invoice line removed]`, notebook outputs cleared, the
  company's name and compiled files removed, and the author's email replaced by GitHub's no-reply
  address. The scan finds whole lines of 4+ words, so shorter fragments could remain. Published the
  same day: the old GitHub repo was deleted and recreated from that copy.*
- [x] `clusters.csv` and any notebook outputs scrubbed of addresses, names, phones and emails;
      add a PII scan test to CI (regex for emails, UK phones, postcodes). *`tests/test_no_pii.py`;
      all notebook outputs cleared 26 Dec 2026, and a test keeps them cleared.*
- [x] Gold set: either kept private, or published as descriptions only after PII scrubbing
      (no invoice IDs, amounts or customer fields). *Kept private (gitignored).*
- [x] Data card states that supplier catalogue data was scraped from public pages, and that
      Deanta keys are synthetic. *`catalogue/DATACARD.md`.*
- [x] README written for an external reader, with the results table and the architecture diagram
      (26 Dec 2026).
- [x] README examples replaced with recorded service output (26 Dec 2026), including one miss.
- [x] **No whole invoice lines in committed files** (26 Dec 2026). `tests/test_no_invoice_text.py`
      scans every text file for invoice lines of 4+ words and 15+ characters, ignoring case and
      spacing. It needs the private data, so it runs locally and skips in CI. Matches left, with reasons:
      - 8 supplier catalogue files (`catalogue_v1.csv` and 7 in `legacy/product_matcher/data/`):
        public product names and sizes that staff also typed.
      - `xljoinery_clean.py`, `dimensions.py`, `test_build`, `test_baselines`, `test_search`,
        `test_recheck` and the scan's own test: the match is only a size, or a fire rating and a size.
      - `llm/prompts/extract_v2.md`: one invented example that staff also happened to type. Editing it
        would invalidate every cached answer.
- [x] `01_current_state.md` no longer names the company (the user's call, 26 Dec 2026).
