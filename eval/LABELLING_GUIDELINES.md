# Gold-set labelling guidelines

**Task:** for each invoice line, choose the catalogue product that was actually sold, or
mark NO_MATCH with a reason. The gold set is the ground truth that every model is scored
against, so consistency matters more than speed. When a rule below doesn't cover a case,
decide, write the decision in **Notes**, and add it to this file.

Run the app: `uv run --group tools streamlit run tools/label_app.py`

## The core principle: infer, don't demand

Descriptions are shorthand. **Label the product that was sold, not the product that is fully
described.** An attribute that isn't written is *unknown*, not *wrong*:

- **Unstated, but only one option exists** → it's determined. Label it *sure*. Thickness is
  the common case: it follows from size and fire rating (35 mm for imperial sizes like
  1981 × 762, 40 mm for metric like 2040 × 826, 44/45 mm for FD30, 54 mm for FD60). In this
  catalogue, thickness is uniquely determined in 99.7% of cases once the other attributes
  are known, so it almost never needs to be written.
- **Unstated, several options, and a trade convention applies** → use the convention (rules 2
  and 4 below: not fire rated, not glazed, single door). Label it *sure* unless something on
  the line hints otherwise.
- **Unstated, several options, no convention** (most often **finish or colour**: about a
  quarter of range+size combinations come in more than one finish) → use price and wording if
  they settle it. Otherwise tick ✔ best guess + ≈ the rest, *unsure*.

Only a line that leaves *no* way to narrow it to a handful of products is `too_vague`.

## Outcomes

| Tick | Meaning |
|---|---|
| ✔ one product | The line is that product. |
| ✔ several products | The line covers several distinct products (e.g. "2 x ely 686, 1 x ely 762"). Tick each. |
| ≈ alternatives | Other products that fit the text **equally** well. Tick ✔ on your best guess and ≈ on the rest, and set confidence to *unsure*. These are the lines a good system should send to REVIEW. |
| NO_MATCH | Nothing ticked + a reason (below). |

### ✔ versus ≈ (read this before ambiguous lines)
- **Exactly one ✔ per product on the line.** Several ✔ means the line sold several *different*
  products, and a system will only be scored correct if it returns all of them. **Never use a
  second ✔ to express "it could be either"**: that is what ≈ is for.
- **≈ test:** *if the system picked this product, would I count it as correct?* Yes → ≈.
  No → leave it unticked. An alternative that staff would have written out if it were the
  case ("frosted", "FD30") is not ≈. Its absence from the line is evidence against it.
- Variants that differ only in thickness are almost always the **fire vs non-fire** pair
  (e.g. `PFOMEX24` 35 mm vs `PFOMEXFC24` 44 mm FD30, same title). Check the FD column in the
  app and apply rule 2.

### Altered doors (policy v2, 13 Dec 2026)
A stock door that was then **cut down, sized down, altered, trimmed or re-lipped** is still
that stock door: it's what came out of stock.
- Tick ✔ the **base door at the size before the alteration**, and tick **Altered**.
  "ely oak door prefinished 610 x 1981 cut down to 560 x 1981" → the Ely 610 × 1981, altered.
- "655 x 1820 made out of 686 x 1981" → the 686 × 1981 door, altered.
- If the base door can't be identified (no range, or no size before the alteration), use
  the normal rules: usually `too_vague`.
- **Made to measure** with no stock door named ("bespoke door made to 720 x 1440") has no
  base door → NO_MATCH `bespoke_size`.

### NO_MATCH reasons
- **bespoke_size**: made to measure, with no identifiable stock door. *Not* for a stock door
  that was cut down (see above).
- **not_in_catalogue**: a real product the supplier sells that catalogue v1 lacks. That
  includes a range that wasn't scraped, a discontinued product, or **a size the range
  comes in on the supplier's site but that the catalogue doesn't list**. Note the evidence
  in Notes (e.g. "XL Joinery lists 686").
- **too_vague**: even with candidates and search, a human can't tell which product it is
  ("internal door 762 x 1981"). This includes **a size that looks like a typo**: the range
  is never sold in that size anywhere ("726" where the range comes in 686 and 762).
- **not_a_door**: frames, linings, services, kits without a door, and **external doors**
  (front, back, stable, hardwood external ranges, doors with cills or letterboxes). External
  doors are out of scope: they're a separate product family, not a catalogue gap.

### Re-check queue
Labels written before a rule changed (v2: altered / external / missing size; v3: pairs and
bi-folds) that the new rule might affect are queued in the app's
sidebar ("Next dev re-check" / "Next test re-check"). Open each one, fix it if needed, and
**save again**, even when nothing changed, to clear it. Work through the test queue
yourself: test items are never shown to Claude.

The same queue holds the **label audit** (v1, 14 Dec 2026): rule-based checks for the
label-error types found on dev. Each warning starts with "audit:" and says what to look at:
- *finish conflict*: the line states a finish and a ✔ or ≈ code has another one;
- *NO_MATCH with a catalogue hit*: the catalogue has the named range at this size (search
  for it; rules 1-3 still apply);
- *second supplier*: another supplier sells the same door and the line names none, so it
  may belong as ≈ (rule 5);
- *unstated fire rating*: a fire-rated code on a line that doesn't mention fire (rule 2).
These are prompts, not verdicts: if the label is right, save it unchanged. The checks look
only at the line, the label and the catalogue, never at a model's answer, so fixing what
they flag can't bias the test score towards a model.

## Matching rules

1. **Size must match.** Width and height must match a catalogue variant (±10 mm for typos
   like 1980/1981). Description order is often W × H ("762 x 1981"); inches are common
   ("30 x 78" = 762 × 1981; "2'6" = 762).
2. **Thickness / fire rating.** "FD30", "fire door" or "fire check" → the 44/45 mm fire
   variant. If fire rating is not mentioned and both exist, choose the standard (35/40 mm,
   non-fire) door.
3. **Finish.** "prefinished/pre-fin/pf" → prefinished; "unfinished/unfin" → unfinished;
   "primed/white primed/wp" → primed. If the finish is not stated and the range exists in more
   than one finish, pick the most likely one from the line price if possible. Otherwise
   tick ✔ best guess + ≈ the others, *unsure*.
4. **Glazing.** "glazed/glass/1L/4 light/clear/obscure" → a glazed variant. Light counts
   (1L, 3L, 4L) matter; "half light" / "long light" are different products. If glazing isn't
   mentioned and the range has solid and glazed versions, choose solid (staff write "glazed"
   when it is).
5. **Supplier.** Lines rarely name the supplier. If a range exists at more than one supplier
   (e.g. Coventry at LPD and Deanta) and nothing (name, price, finish wording) separates them,
   use ✔ + ≈ and *unsure*.
6. **Pairs / bi-folds** (policy v3, 13 Dec 2026). "pair", "french doors", "bifold":
   - If the supplier sells a **pair or bi-fold product** of that range at that size, tick it.
     LPD and XL Joinery do (`BFOMEX30` Oak Mexicano Bi-Fold, `GOPPAL54` Palermo Oak Pair).
     Pairs are listed at their **combined** width ("pair 1981 x 1168").
   - Otherwise the line is **two single doors**: tick the single door at the leaf size
     given ("ravello pair 610 x 1981" → the single Ravello 610). Deanta sells no pairs or
     bi-folds, so Deanta ranges always go this way.
   - The size usually decides: a leaf size (610, 686, 762) means singles, and an opening
     width (1168, 1220, 1524) means a pair product.
7. **Price as evidence.** Unit price = line amount / quantity. Only XL Joinery has catalogue
   prices; treat price as a hint, not proof (trade discounts, fitting included).
8. **Don't anchor on candidate order.** The first candidates come from the v1 matcher, which
   is the baseline being evaluated. If the top candidates look wrong, use the search box
   (filter by supplier/width) before deciding.

## Confidence
- **sure**: you would bet on it.
- **unsure**: plausible, but a second person could reasonably disagree. Unsure labels are
  reported separately in evaluation.

## Agreement check
After labelling everything, wait at least a week and re-label a random 50 items blind
(`labels_recheck.jsonl`). Agreement on those 50 is the noise floor for every metric:
no model can be meaningfully better than the labels are consistent.
