# Simulated drift test

Written by `uv run python -m resolver.analytics.drift`. Totals only, no invoice text.

The 8 Ely ranges are held out of the catalogue for 2022 H1, then added
back. Lines are backfilled door lines, gold lines left out.

## What monitoring would show

| Period | Catalogue | Lines | ASSIGN | REVIEW | NO_MATCH |
|---|---|---|---|---|---|
| 2021 H2 | full | 219 | 144 (65.8%) | 24 (11.0%) | 51 (23.3%) |
| 2022 H1 | without Ely | 236 | 56 (23.7%) | 31 (13.1%) | 149 (63.1%) |
| 2022 H2 | full | 239 | 148 (61.9%) | 19 (7.9%) | 72 (30.1%) |

With no drift, NO_MATCH per quarter runs from 21% to 41%
(quarters with at least 50 lines).

## The same 2022 H1 lines, with and without Ely

| | Catalogue | Lines | ASSIGN | REVIEW | NO_MATCH |
|---|---|---|---|---|---|
| 2022 H1 | full | 236 | 138 (58.5%) | 14 (5.9%) | 84 (35.6%) |
| 2022 H1 | without Ely | 236 | 56 (23.7%) | 31 (13.1%) | 149 (63.1%) |

82 of these lines are assigned to Ely with the full catalogue. Without it:

| Decision | Without the missing-range check | With it (the service now) |
|---|---|---|
| ASSIGN | 14 (17.1%) | 0 (0.0%) |
| REVIEW | 2 (2.4%) | 16 (19.5%) |
| NO_MATCH | 66 (80.5%) | 66 (80.5%) |

- For 14 lines the judge picks another range's code: wrong wherever Ely was right. Judge
  confidence: high 8, medium 6. Ranges picked: Eton 12, Eindhoven 2.
- The missing-range check (`resolver.decide.missing_range`) sends 14 of the
  14 to REVIEW, and 0 of the other lines.
- Of the other 154 lines, 8 (5.2%)
  changed decision or code. Judge run-to-run noise is about 5% of lines.

## Limits
- The recovery is exact by construction: the full-catalogue periods replay saved answers.
- "Ely lines" are the pipeline's own assignments, not hand labels.
- One range, one half-year, one run.

<!-- hand-written from here: kept when the report is regenerated -->
## What it means

- **The gap is visible.** NO_MATCH reaches 63%, well above the 21-41% it covers in normal
  quarters, and ASSIGN falls by more than half. Someone watching the metrics page would see it.
- **A smaller gap might not be.** Ely is the largest range, about a third of these lines. NO_MATCH
  already moves by 20 points between quarters, so a range with a few percent of lines would be
  lost in that.
- **The rates hid the worst part.** Without the check, 14 lines got a confident code for a
  different door: 1 in 5 of everything assigned in the period. Only reviewers overriding codes
  would show that, and assigned lines are the ones least likely to be reviewed.
- **The pipeline already had the warning.** On all 14 the LLM extraction had read the range as Ely
  and reported it wasn't in the catalogue, but nothing used that. The missing-range check, added
  because of this test, now does. It holds a code back only if the missing name also doesn't
  resemble the assigned range, because lines often shorten or misspell a range we do have.
- **What this doesn't prove.** The check was designed after seeing these 14 lines, so this table
  shows that it works as intended, not how it would do on another missing range.
