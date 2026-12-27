# Invoice Product Code Resolver

Turns messy, hand-typed invoice lines into supplier product codes, and says when it isn't sure.

The data comes from a summer job at a UK door supplier, where staff typed free-text descriptions
instead of product codes. That broke stock tracking and sales analytics: nobody could say which
doors were selling. This project reads each line and gives one of three answers:

| Invoice line | Answer |
|---|---|
| `2 no. ely oak prefin 27 x 78` | **ASSIGN** `DEA-ELY-PREFINISHED-OAK-686x1981x35` |
| `mexicano wht primed 762x1981 cut down to 1900` | **ASSIGN** `WFMEX30`, flagged as altered |
| `ely oak prefin 6 light or 5 light, 27 x 78` | **REVIEW**: three glazed Ely doors for a person to choose from, including the 5-light and the 6-light |
| `oak fire door 33in, customer to confirm style` | **NO_MATCH**: too vague to have one code |
| `ely oak prefin glzd 27 x 78` | **NO_MATCH**, which is a miss: the catalogue has several glazed Ely doors this size, so it should have gone to REVIEW |

_The answers are the service's real output, recorded on 26 December 2026. The lines are invented, because
real invoice text is never published, and I chose them to show each kind of answer, so they say nothing
about accuracy. The results below do._

![The demo page: Find codes fills in the product code for each invoice line, and a person picks from three options on the line it isn't sure about](docs/demo.gif)

_The demo page, replaying recorded answers for an invented invoice. To try it, open
[`demo/index.html`](demo/index.html) from a copy of this repo; it needs no server or API key._

## Results

Measured once on 153 hand-labelled door lines from the newest invoices, with everything frozen
beforehand:

| | v1 (fuzzy matching) | v2 (this project) |
|---|--:|--:|
| Lines coded automatically | 88.2% | 56.9% |
| **Of those, correct** | **52.6%** | **93.1%** (95% CI 87.4–97.8%) |
| Lines sent to a person with a top 3 | none | 12.4% |
| API cost per 1,000 lines | £0 | £0.46 |

v1 gave nearly every line a code and was wrong about half the time. v2 codes fewer lines, is right far
more often, and hands over or declines the rest. **It still missed its main target of 98% precision**:
6 of its 87 assigned codes were wrong.

| Target | Result | |
|---|--:|---|
| At least 98% of assigned codes correct | 93.1% | missed |
| At least 60% of lines coded automatically | 56.9% | missed |
| NO_MATCH F1 at least 85% | 82.7% | missed |
| Right code in the top 3 at least 95% of the time | 95.8% | met |
| p95 latency under 3 s | mean 3.8 s | p95 not measured |

These numbers describe `policy_v1`. The service now runs `policy_v2`, which adds one safety check (see
[What didn't work](#what-didnt-work)) and hasn't been measured on test. Full tables, intervals and
ablations are in [`docs/results.md`](docs/results.md).

## How it works

```mermaid
flowchart TD
    A[Invoice line] --> B["Rules: sizes, fire rating, finish, exact codes"]
    A --> C["LLM extraction: range name, alterations<br/>(personal details removed first)"]
    B --> D["Retrieval: filter by size and fire rating,<br/>then rank by words and attributes"]
    C --> D
    K[("Catalogue<br/>3,822 door variants")] --> D
    D -->|top 10| E["LLM judge: pick one or none,<br/>with a confidence"]
    E --> F{Decision policy}
    F -->|medium or high confidence| G{"Named range missing<br/>from the catalogue?"}
    G -->|no| H[ASSIGN]
    G -->|yes| I[REVIEW: top 3]
    F -->|low, or none with a strong retrieval score| I
    F -->|none with a weak retrieval score| J[NO_MATCH]
    H --> L[Reviewer page]
    I --> L
    J --> L
    L -->|feedback| M["Retrain, then a promotion gate"]
```

- **The LLM can't invent a code.** The judge (Claude Haiku 5.5) can only choose from the 10 retrieved
  products or say none fits.
- **It works without the LLM.** If the API fails or the budget runs out, rules and retrieval still
  answer, but such a line is never assigned automatically.
- **Spend is capped in code.** Every call is checked against a hard cap and cached. The whole project
  has cost $1.55 so far.

What each part adds, on the 96 dev lines that have a code:

| System | Right first pick |
|---|--:|
| v1 matcher | 68.8% |
| Rules and retrieval, no LLM | 86.5% |
| + LLM extraction | 89.6% |
| + LLM judge (the full system) | 95.8% |

## What didn't work

- **The precision target.** On the development lines, 0 of 78 assigned codes were wrong; on test, 6 of
  87 were. The prompts had been tuned on those development lines, and some of their labels were
  corrected where the model disagreed, so they looked better than they should have.
- **Fine-tuning.** Three retrieval candidates (off-the-shelf embeddings, fine-tuned embeddings, and
  a learned way of combining scores) went through a promotion gate agreed in advance. None passed. The best fixed 5
  lines and broke 1, which could be luck (p = 0.109). See [`docs/learning_loop.md`](docs/learning_loop.md).
- **Noticing a missing product range.** I removed the most common range from the catalogue to
  see what would happen. The NO_MATCH rate jumped from 35.6% to 63.1%, as hoped, but 14 of the 82 affected
  lines got a confident code for a *different* door. The system had already noticed that the range was
  missing and wasn't using it. A check now sends those lines to review, though it has only been
  tested on the case that prompted it. See [`docs/drift_test.md`](docs/drift_test.md).

## v1 to v2: what I learned

v1 (2025, in `legacy/`) was a line-category classifier and a fuzzy matcher over scraped supplier
catalogues. I audited it before building v2 ([`docs/01_current_state.md`](docs/01_current_state.md)).

1. **A high score can measure the wrong thing.** The v1 classifier scored 97%, but 81% of its test
   labels were exactly what my own keyword rules had produced. On the lines the rules hadn't
   labelled, it scored about 90%.
2. **Try the simple model first.** Fine-tuned BERT and TF-IDF with a linear SVM were level: 97.4% and 97.3%.
3. **Build the evaluation before the model.** The v1 matcher had no labelled answers, so I couldn't
   say how often it was right. It was 52.6%. v2 started with labelling rules, a hand-labelled set and a
   split by date.
4. **Let the system say "I don't know".** v1 had no threshold for "no match". Of the 153 test lines, 57
   have no single right code in the catalogue.
5. **Decide what counts as success before looking.** The test run and the promotion gate had rules
   fixed in advance, which is why this page reports misses.

## Limits

- **Internal doors only.** They're about a quarter of the invoice lines. Locks, handles and hinges are
  about half, and need their own catalogues.
- **Small samples.** 155 development and 153 test lines, labelled by one person. The test precision
  could plausibly be anywhere from 87% to 98%.
- **One company's invoices**, matched to three suppliers (LPD, Deanta and XL Joinery).
- **Some codes are generated.** 1,237 of the 3,822 are built from the product's attributes, including
  every Deanta door, because Deanta publishes no codes.

## Setup

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync --group dev              # v2 + dev tools (CPU, lightweight)
uv sync --group dev --extra legacy   # + everything needed to re-run the v1 notebooks (torch etc.)

uv run pytest                    # tests
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pre-commit install        # run the same checks on every commit
```

Catalogue and gold set:

```bash
uv run python -m resolver.catalogue.build     # rebuild catalogue/catalogue_v1.csv from the raw scrapes
uv run python -m resolver.gold.sample         # draw the gold set (needs the private invoice data)
uv run --group tools streamlit run tools/label_app.py   # label it (see eval/LABELLING_GUIDELINES.md)
```

LLM stages (Claude Haiku 5.5; optional, budget-capped, cached):

```bash
cp .env.example .env                 # then paste your key: ANTHROPIC_API_KEY=...
uv run python -m resolver.eval.run --system b4_llm_extract   # LLM extraction + hybrid
uv run python -m resolver.eval.run --system b5_llm_judge     # + LLM judge over top 10
uv run python -m resolver.llm.spend  # spend so far vs the caps
```

Paid systems never run as part of the default evaluation. A hard budget guard refuses any
call that could push spend past `RESOLVER_LLM_BUDGET_TOTAL_USD` (default $4) or
`RESOLVER_LLM_BUDGET_PER_RUN_USD` (default $1), and every response is cached on disk, so a
re-run costs nothing.

## Run the service with Docker

```bash
docker compose up --build        # http://localhost:8000/ (reviewer page), /docs (API)
RESOLVER_PORT=8080 docker compose up    # if port 8000 is taken
```

The image is CPU only and holds just `src/` and the catalogue (`.dockerignore` is an
allowlist, so no invoice data goes in). It answers rules-only at $0 by default. To use the
LLM stages, set `ANTHROPIC_API_KEY` and `RESOLVER_LLM_BUDGET_PER_RUN_USD` (e.g. `0.50`) in
your shell or `.env`. The project's LLM cache and spend ledger (`.cache/llm`) and reviewer
feedback (`data/feedback`) are bind-mounted, so the total budget cap counts container runs
too. So are the monitoring records (`data/monitoring`). CI builds the image and runs `scripts/docker_smoke.sh` against it.

## Monitoring

`/metrics` shows ASSIGN / REVIEW / NO_MATCH rates, how often reviewers override an assigned
code, judge confidence, fallbacks, LLM cost and latency (JSON at `/v1/metrics?days=30`). The
service writes one record per resolved line to `data/monitoring/` (gitignored). A record holds
no invoice text, line ids or product codes.

## Repository layout

```
src/resolver/           v2 package
  catalogue/ normalise/ retrieve/ llm/ decide/   the pipeline
  serve/                                         API, reviewer page, monitoring
  gold/ eval/ audit/ baselines/                  labelling, evaluation, v1 baselines
  learn/ analytics/                              retraining loop; backfill and drift test
catalogue/              door catalogue v1 (3,822 variants) + manifest + data card
eval/                   labelling guidelines (the labelled lines are private)
notebooks/              analytics on the backfilled invoices
demo/                   the demo page (static, recorded answers)
tests/                  v2 tests, characterisation tests of the v1 parser, a PII guard
docs/                   results, calibration, learning loop, drift test, v1 audit, plan
legacy/classifier/      v1 category classifier (scripts, FastAPI demo, notebooks, reports)
legacy/product_matcher/ v1 catalogue scrapers, cleaners, attribute parser, fuzzy matcher
```

The design background is in [`docs/02_research_and_approaches.md`](docs/02_research_and_approaches.md)
and the phased plan in [`docs/03_plan.md`](docs/03_plan.md).

Legacy scripts can be run from any directory; paths resolve relative to each script.
The v1 MLflow store (`legacy/classifier/mlruns`, not committed) records absolute artifact
paths from an old machine location, so the v1 report generator can't fetch artifacts for
those historical runs.

## Data policy

Invoice data is **never committed**. Raw exports contain customer contact details, and staff
sometimes typed delivery addresses into line descriptions. `.gitignore` blocks every
invoice-derived file, and `tests/test_no_pii.py` fails CI if anything that looks like an email,
phone number or street address is committed. `tests/test_no_invoice_text.py` looks for whole invoice
lines in the repo; it needs the private data, so it runs locally and skips in CI. The supplier catalogue files in
`legacy/product_matcher/data/` were scraped from public product pages.
