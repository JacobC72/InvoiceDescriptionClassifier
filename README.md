# Invoice Product Code Resolver

Turns messy, hand-typed invoice lines into supplier product codes.

```
"[invoice line removed]"   →   DEA-ELY-UNF-HG-610x1981   (ASSIGN, p=0.97)
"[invoice line removed] altered to 1840" →   NO_MATCH (bespoke size)
"[invoice line removed]"                      →   REVIEW: top-3 candidates
```

The data comes from a summer job at a UK door supplier, where staff typed free-text descriptions
instead of product codes. That broke stock tracking and sales analytics.

## Status

| | |
|---|---|
| **v1** (2025, `legacy/`) | Two early projects: a 7-class line-category classifier (TF-IDF models and fine-tuned BERT), and a rule-based + fuzzy matcher against scraped supplier catalogues. |
| **v2** (in progress, `src/resolver/`) | Retrieve → rerank → LLM-judge pipeline with calibrated ASSIGN / REVIEW / NO_MATCH decisions, a labelled evaluation set, an API, and CI. |

- [`docs/01_current_state.md`](docs/01_current_state.md): audit of v1, covering what it does and what's wrong with it
- [`docs/02_research_and_approaches.md`](docs/02_research_and_approaches.md): problem framing, candidate approaches, target architecture
- [`docs/03_plan.md`](docs/03_plan.md): project approach and phased implementation plan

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
src/resolver/           v2 package (catalogue/, gold/, baselines/, normalise/, retrieve/, llm/, eval/)
catalogue/              door catalogue v1 (3,822 variants) + manifest + data card
tests/                  v2 tests + characterisation tests of the v1 parser + a PII guard
docs/                   audit, research, plan
legacy/classifier/      v1 category classifier (scripts, FastAPI demo, notebooks, reports)
legacy/product_matcher/ v1 catalogue scrapers, cleaners, attribute parser, fuzzy matcher
```

Legacy scripts can be run from any directory; paths resolve relative to each script.
The v1 MLflow store (`legacy/classifier/mlruns`, not committed) records absolute artifact
paths from an old machine location, so the v1 report generator can't fetch artifacts for
those historical runs.

## Data policy

Invoice data is **never committed**. Raw exports contain customer contact details, and staff
sometimes typed delivery addresses into line descriptions. `.gitignore` blocks every
invoice-derived file, and `tests/test_no_pii.py` fails CI if anything that looks like an email,
phone number or street address is committed. The supplier catalogue files in
`legacy/product_matcher/data/` were scraped from public product pages.
