# Data card — door catalogue v1

`catalogue_v1.csv`: one row per orderable internal-door variant (range × finish × glazing ×
size). Built by `uv run python -m resolver.catalogue.build`. The exact content is pinned by
the `sha256` in `manifest.json`, and every gold label records the hash it was made against.

## Sources

| Supplier | Raw file(s) in `legacy/product_matcher/data/` | Scraped | Rows | Codes |
|---|---|---|--:|---|
| LPD Doors | `lpd_products_raw_old.csv` (codes) + `lpd_products_raw.csv` (categories) | Dec 2025 | 2,044 | 1,962 supplier, 82 generated |
| XL Joinery | `xljoinery_products_raw.csv` | Dec 2025 | 623 | all supplier SKUs |
| Deanta | `deanta_products_raw.csv` | Dec 2025 | 1,155 | all generated (Deanta publishes none) |

All data comes from the suppliers' public product pages, collected by the v1 scrapers in
`legacy/product_matcher/src/*_scraper.py`. No invoice or customer data is in this file.

**Scope:** internal doors only, including pairs, bi-folds, pocket doors and room dividers.
Frames, linings, mouldings, ironmongery and external doors are excluded.

## Fields

`code`, `code_source` (supplier | generated), `supplier`, `title` (official name),
`range_name`, `material`, `colour`, `finish` (prefinished | primed | unfinished | laminate),
`glazing` (glazed | unglazed | solid), `glass_type`, `door_type`, `fire_rating` (minutes),
`height_mm`, `width_mm`, `thickness_mm`, `price_gbp` (XL Joinery only), `source_url`,
`official_description` (title + size).

Attributes other than size come from the supplier's own fields where they exist (LPD
*Finish Type* / *Fire Rating*, Deanta *Finish*), otherwise from keyword rules over the title
(`src/resolver/catalogue/attributes.py`).

## Generated codes

Products without a usable supplier code get a deterministic, readable key built from the
title and size, e.g. `DEA-ELY-WHITE-FD60-610x1981x54`. These keys are **not** real supplier
codes. They're stable as long as the supplier's title and size don't change.

## Known issues

- **Misaligned LPD codes.** The older LPD scrape attached some codes to the wrong size
  variant (e.g. `ARNGREGL30`, a 30″ code, on a 27″ door). LPD and XL Joinery codes encode
  the width (`…27` = 27″, `…726` = 726 mm), so the builder checks every code against its
  size. 51 mismatches and 2 codes shared by different products were replaced by generated
  keys, and 30 LPD variants had no code at all.
- **Catalogue is newer than the invoices.** Invoices run Nov 2020 – Sep 2024; the scrape is
  from Dec 2025. Ranges discontinued in between are missing, so some genuine invoice lines
  are correctly NO_MATCH (`not_in_catalogue`). This is the drift a production system would
  face.
- **Missing finish** on 192 rows (130 XL Joinery, mostly unfinished oak whose title doesn't
  say so).
- **Missing fire rating:** 19 rows are 44–45 mm thick (a fire-door thickness) but the source
  gives no rating. They're left at 0 rather than guessed.
- **Prices** exist only for XL Joinery, and are December 2025 list prices, not the trade
  prices on the invoices.
- **Range names** are derived by removing known colour/finish/door words from titles. 315
  distinct ranges; a few may still include a style word ("Original Suffolk 2XG").
- **Coverage gaps found while labelling the gold set** (first ~100 labels, Oct 2026): about
  30% of door lines are `not_in_catalogue`. The causes:
  - **External doors** (Hemlock, Kildare, Malton, composite, garage), out of scope by design.
  - **Discontinued LPD ranges** (e.g. Miami; Majestic `MAJOAK33` and London Glazed `WFLONG30`
    were found online but aren't in the Dec 2025 scrape).
  - **JB Kind**, a supplier that was never scraped.
  - **Deanta bi-folds and pairs**: orderable, but not on Deanta's public site (probably on
    the trade portal only).
  These are candidates for catalogue v2. Expanding the catalogue would turn some
  `not_in_catalogue` gold labels into matches, so those items need re-labelling against v2.
- `codes_sha256` in `manifest.json` hashes only the code list. Attribute fixes (e.g. adding
  "blonde" as a colour) change `sha256` but not `codes_sha256`, so existing gold labels stay
  valid.
