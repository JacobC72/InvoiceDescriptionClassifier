# 01 — Current State (v1 baseline)

An honest audit of what exists, what it actually does, and where it falls short.
Written October 2026, looking back at work done in late 2025 on data from a summer job at a UK door supplier.

---

## 1. The business problem

Staff wrote free-text descriptions on invoices instead of using product codes. For example
(invented lines in the same style):

```
2 no. ely oak prefin 27 x 78
mexicano wht primed 762x1981 cut down to 1900
3in chrome tube latch x4 pls
oak fire door 33in, customer to confirm style
```

Consequences: no stock tracking from sales, and no reliable sales analytics
("Are white or oak doors more popular?", "Which door range sells most?").

**Target capability:** given a messy invoice line, return the supplier's product code, e.g.
`TEXMEXGL30` → *White Textured Mexicano Glazed 1981 × 762mm / 30"*. Once the code is known,
the official description, attributes and stock record all follow from it.

## 2. v1 is two projects, joined by a CSV

The work lives in **two separate folders**, and the interview story merges them:

| | **A. InvoiceDescriptionClassifier** (this repo) | **B. ProductMatcher** (`../ProductMatcher`, not under git) |
|---|---|---|
| Question | What *type* of item is this line? (7 categories) | Which *catalogue product* is this door line? |
| Method | Keyword weak labels + manual review → TF-IDF models and fine-tuned BERT | Web-scraped supplier catalogues + regex attribute parser + `rapidfuzz` scoring with rule-based penalties |
| Output | Category label | Best-matching product (range page) + 0–100 score |

**How they connect:** project B copies A's `final_labeled.csv` and only runs on the
**1,906 lines labelled `Internal Door`**. So "classify the product type, then match the
doors" is accurate as a pipeline. Two corrections to the interview notes, though:
- The door filter used the **labels** (keyword rules plus manual review), not BERT predictions.
  The fine-tuned BERT is a separate category classifier and isn't part of the matching run.
- There are no "BERT embeddings" in either pipeline. Sentence embeddings only appear in A's
  exploratory clustering notebook.

A defensible one-line version: *"I first built a category classifier to separate out the
door lines, then matched door lines to scraped supplier catalogues with a rule-based parser
and fuzzy scoring."*

---

## 3. Project A — category classifier

### 3.1 Pipeline

```
raw_customer_invoices.csv (accounting export, 9,739 lines, 2,919 invoices, Nov 2020 – Sep 2024)
        │
        ▼  notebooks/00_raw_data_labelling.ipynb
  keyword rules ─► filtered_labels.csv (weak, may be multi-label "Handle; Lock")
  + earlier model labels (labeled_data.csv) ─► outer merge ─► compared.csv
  + manual labelling of disagreements (to_label_labeled.csv)
        │
        ▼
  final_labeled.csv (7,587 lines, 7 classes) ───────────────► used by Project B
        │
        ▼  src/data/preprocess.py — lowercase/strip, invoice-level 80/20 split
  train.csv (6,137) / test.csv (1,450)
        ├─► src/supervised/compare_models.py   TF-IDF(1–2gram) + 7 sklearn models, GridSearchCV, MLflow
        ├─► src/supervised/basic_train_model.py TF-IDF + LogReg → app/model/invoice_classifier.pkl
        └─► src/supervised/finebert.py          fine-tuned bert-base-uncased, 3 epochs, MLflow
                │
                ▼
  src/evaluation/* → reports/model_report.html;  app/main.py FastAPI POST /predict
```

### 3.2 Labels and results

| Category | Rows | | Model (test, n=1,450) | Acc. | W-F1 |
|---|--:|---|---|--:|--:|
| Internal Door | 1,906 | | Fine-tuned BERT | 0.9745 | 0.9745 |
| Lock | 1,898 | | TF-IDF + Linear SVM | 0.9731 | 0.9731 |
| Other | 1,406 | | TF-IDF + LogReg (deployed) | 0.9703 | 0.9703 |
| Handle | 1,127 | | TF-IDF + Random Forest | 0.9621 | 0.9617 |
| Hinge | 683 | | TF-IDF + MLP | 0.9600 | 0.9600 |
| Fitting | 381 | | TF-IDF + Decision Tree | 0.9600 | 0.9598 |
| Delivery | 186 | | TF-IDF + Naive Bayes / KNN | 0.931 / 0.903 | — |

Exploration (`notebooks/clustering.ipynb`): mpnet embeddings with K-means (k=10), DBSCAN,
agglomerative clustering and UMAP, plus unsupervised SimCSE adaptation of MiniLM (silhouette
went from 0.118 to 0.047).

### 3.3 Assessment
- **The evaluation is mostly circular.** 81% of test labels are exactly the keyword-rule
  output, so 97% largely measures agreement with the rules. The rules were never scored as
  a baseline. **Re-measured** (`docs/v1_classifier_audit.md`): rules alone score 81.0%. On
  the 276 test lines the rules did *not* label (the only non-circular subset), the
  models drop to **90.2% (SVM) / 90.9% (BERT)**, CIs about ±3.5 pt. That's the honest headline.
- **There's leakage through repeated text.** 24% of test rows have an exact-duplicate
  description in train. The invoice-level split doesn't prevent this.
- **Some labels are wrong**, e.g. a tin of paint is labelled `Hinge`.
- **Fire doors were filed under "Other".** The keyword rule `"fd30" → Other` sent 382
  door-sized lines (mostly FD30 internal doors) to "Other", so the v1 matcher, which only ran on
  "Internal Door" lines, never saw them.
- **BERT ≈ SVM** on every subset: 97.4 vs 97.3% overall, 96.7 vs 96.5% on unseen text,
  90.9 vs 90.2% where the rules didn't decide, with all CIs overlapping. The task is lexically
  separable, so TF-IDF is enough. (BERT's much higher macro-F1 on unseen text is one Delivery
  line, n=1: noise, not generalisation.)
- **Silhouette was the wrong yardstick** for embeddings that need to match descriptions to
  products. Recall@k against labelled pairs is what matters.
- **Good parts:** the invoice-level split, MLflow tracking, saved misclassifications, and a
  weak-supervision-style labelling loop.

---

## 4. Project B — product matcher (`../ProductMatcher`)

### 4.1 Pipeline

```
src/{lpd,deanta,xljoinery}_scraper.py   requests + BeautifulSoup, paginated product pages
        │  → data/*_products_raw.csv
        ▼
src/*_clean.py   parse sizes (mm / inch), infer fire rating (FD30/60), glazing
        │        (glazed/unglazed/solid), finish, "Model_Keywords" (title minus stop words)
        │  → data/*_doors_clean.csv   (LPD 2,291 + Deanta 1,167 + XL 623 = 4,081 door variants)
        ▼
src/description_parsing.py :: parse_attributes(text)
        • fire rating regex (fd30 / 30 min), removed from text first so "30" isn't read as a width
        • dimensions: two numbers > 500 → mm; else imperial lookup (78→1981, 30→762, 33→838 …)
        • glazing intent: substring check, then rapidfuzz on synonyms (glz, glass, beaded …)
        • finish intent: prefinished / unfinished / primed
        • clean_text: strip numbers, sizes and attribute words → leaves e.g. "ely oak"
        ▼
src/match.py :: find_hierarchical_match(text, catalogue)
        L1  block on height & width (±10 mm)            → else "No Dim Match"
        L2  hard filter on fire rating if stated         → else "No Fire Match"
        L3/4 score = 0.9·token_set_ratio + 0.1·ratio(clean_text, Model_Keywords)
             − 25 if candidate is fire-rated but input isn't
             − finish penalty (0/15/25, with white≈primed and a "black door" exception)
             − glazing penalty (0/10/30)
        → argmax → (row index, score, product page title)
        ▼
notebooks/testing.ipynb  runs all 1,906 "Internal Door" lines → data/matched_results.csv
                         score histogram; manual inspection in score buckets
                         (score_1_to_40.csv, score_40_to_60.csv, score_60_to_80.csv)
notebooks/attempt2.ipynb prototype: split multi-product lines on and / & / ; / newline
```

### 4.2 Results (`matched_results.csv`, 1,906 door lines)

| Outcome | Lines |
|---|--:|
| Score ≥ 90 | 964 |
| Score 60–89 | 612 |
| Score 1–59 | 205 |
| No size match in catalogue | 119 |
| Matched, but penalties pushed the score to 0 | 6 |

304 distinct catalogue products matched. **There is no labelled ground truth**, so how often
the matches are correct is unknown. The score is a heuristic similarity, not a probability,
and the buckets were checked by eye.

### 4.3 Assessment
- **It returns a product page, not a product code.** The clean catalogues dropped the code
  columns, and `find_hierarchical_match` returns the DataFrame row index and the page title.
  Codes are recoverable for two of the three suppliers:

  | Supplier | Codes available | Notes |
  |---|---|---|
  | XL Joinery | 623 / 623 | `SKU` column in raw scrape |
  | LPD | 2,241 / 2,291 clean rows | only in `lpd_products_raw_old.csv` (`Code`, e.g. `TEXMEX5P27`); the newer scrape lost it |
  | Deanta | 0 / 1,167 | scraper never captured codes, so it needs a re-scrape or price list |

- **Doors only.** Locks, handles and hinges, which make up about half the invoice lines, have
  no catalogue.
- **The scoring is hand-tuned.** Weights (0.9/0.1) and penalties (10/15/25/30) were set by
  inspection, with no validation set to tune or test them against.
- **It always returns a best match**, even at a score of 20, because there is no
  "no match" threshold. The score-bucket CSVs show the low end is mostly wrong
  (e.g. a softwood ledged-and-braced door matched to *Deanta Cambridge Oak*).
- **The parser is brittle.** It handles only two dimensions, ignores thickness, and has no
  handling for feet-and-inches (`2'6`). "Altered to 1840 high" gets read as a size, which kills
  candidates. The imperial map has no 35 (thickness).
- **Size not in the catalogue:** 119 lines are undersized or bespoke doors, which correctly
  have no code. That's a real "no match" class.
- **Engineering:** not under version control, no requirements file, no tests, and
  notebook-relative paths.
- **Good parts:** scraping the catalogues to get a labelled product space, blocking on size
  (cheap and high-precision), rules for domain-specific things (FD30, imperial sizes), and
  early recognition of multi-product lines.

---

## 5. Repo hygiene (project A)

| Area | State |
|------|-------|
| README, Dockerfile, `predict.py`, `clustering.py`, `code_matching.ipynb` | Empty files |
| `requirements.txt` | UTF-16 `conda list` freeze with local `file://` paths, so it can't be installed elsewhere |
| Paths | Relative to the working directory; `report_generator.py` uses a bare `from model_comparison import` |
| Tests / CI | None |
| Tracked artefacts | `invoice_classifier.pkl`, `__pycache__/*.pyc` |
| Data / PII | Raw invoices contain customer names, emails, phones and addresses. `data/` is gitignored, but the tracked `notebooks/clusters.csv` contains some street addresses. Scrub it before the repo is public |
