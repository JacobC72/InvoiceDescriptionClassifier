# PLAN — Invoice Product Code Resolver (v2)

## Goal and audience
Turn messy, hand-typed invoice lines from a UK door supplier into supplier product codes,
with calibrated ASSIGN / REVIEW (top-3) / NO_MATCH decisions. It is a **portfolio project
for AI / ML Engineer interviews**. The repo has been public since 26 Dec 2026, after the
pre-publication checklist passed.

**Product goal: identify every product on an invoice, not only doors** (recorded 24 Dec
2026). The product exists to cut the time spent chasing up product codes. Doors are stage 1,
because that's where the catalogue and the v1 work were. Later stages cover every other
family: ironmongery (locks, handles, hinges), door-adjacent products in "Other" (frames,
linings, architraves, glass, paint…), and charges (delivery, fitting), which are only
identified as charges and get no code. Each product family needs its own catalogue,
attributes and calibration, with a router deciding the family first; the
pipeline shape (parse → retrieve against a catalogue → judge → calibrated decision) carries
over. Stage order: by number of lines (see Decisions).

Full detail (approach, success criteria, repo layout, phase-by-phase checklist, interview
mapping, pre-publication checklist) lives in [`docs/03_plan.md`](docs/03_plan.md). This
file is the short operational view, and the two are kept consistent.

## Decisions (with reasons)
- **CPU only.** No GPU is available. GPU work (phase 9) waits for a small Vast.ai budget.
- **LLM is a core stage, hard-capped.** Claude Haiku via the API, with a £10 project cap
  enforced in code ($4 total and $1 per run by default), a disk cache, and a rules-only
  fallback. Reason: the AI-engineering framing matters for the target roles, and the
  money is real.
- **Deanta keys are synthetic** and built from attributes, because Deanta publishes no codes.
- **Catalogue v1 is frozen** for this evaluation so labels and metrics stay comparable.
  Expansion happens as versioned catalogues with before/after numbers.
- **Evaluation first, with a time split.** Dev (older invoices) is for tuning. Test (newest
  invoices) is run once, at the end of phase 5. *(superseded 2026-12-24: test is a
  reusable benchmark, see below)*
- **Test labels are never read for anything but counts.** That covers notes, failures and
  descriptions. Reason: anything learned from test leaks into the design and inflates
  the final number. Dev notes are fair game.
- **No invoice text in committed files.** Labels and items stay in gitignored `eval/gold/`.
  PLAN, LOG and docs mention range names and counts only.
- **Gold set size:** proceeding with **155 dev / 153 test** labelled (of 250 / 250), decided
  13 Dec 2026. CIs will be wide, and we report them.
- **Altered doors get the base code plus `altered = true`** (decided 13 Dec 2026). This
  covers lines where an identifiable catalogue door was cut down, re-sized or re-lipped.
  It replaces "altered means NO_MATCH (bespoke_size)" in the guidelines and the
  judge_v1 prompt. `bespoke_size` stays only for made-to-measure doors with no
  identifiable base door. Reasons: the base door is what came out of stock, so it's what
  stock tracking and analytics need; it matches how the dev set was labelled in
  practice; and "code + altered flag" is a richer output than a blanket NO_MATCH.
- **External doors are out of scope and labelled `not_a_door`** (decided 13 Dec 2026),
  never `not_in_catalogue`. Reason: they're a separate product family that the catalogue
  doesn't aim to cover, so they shouldn't count as catalogue gaps.
- **A size the range isn't listed in is split by cause** (decided 13 Dec 2026). If the
  supplier sells that size, the label is `not_in_catalogue`, because it's a real gap. If
  the size looks like a typo or exists nowhere, the label is `too_vague`. Reason: this
  keeps the catalogue-gap count honest for catalogue v2.
- **Pairs and bi-folds: use the set's code if the supplier sells one, otherwise the single
  door** (decided 13 Dec 2026, labelling policy v3). LPD (81) and XL Joinery (40) list pairs
  and bi-folds as their own products, and pairs are listed at their combined width. Deanta
  has none, so "Deanta X pair 610 x 1981" is two single 610 doors and the label is the single
  door code. Reason: the user found that Deanta pairs and bi-folds have no listing and are
  sold as single leaves. The catalogue check showed LPD and XL do sell sets. This
  supersedes guideline rule 6 ("a single door is not a match for a pair") and the
  judge_v2 rule that "pair" rules out a single door.
- **Test labels are audited by model-independent checks** (decided 13 Dec 2026).
  Rule-based checks for the label-error types found on dev flag test items into the
  label app's re-check queue. Only counts are printed, and the user reviews each item.
  The checks use only the line, the label and the catalogue, never model predictions,
  and run on every test item. Reason: dev showed label errors from the label app's
  search blind spot and missed supplier alternatives. Fixing test labels only where a
  model disagrees would bias the final score upwards.
- **A product missing from catalogue v1 can't be a ✔ or ≈** (decided 14 Dec 2026). When
  the right product exists but v1 lacks it (e.g. a size or glazed variant the supplier
  sells), label the closest equivalent catalogue code as unsure if one fits, and record
  the gap for catalogue v2. Reason: v1 is frozen so labels and metrics stay comparable.
- **Top-k is "acceptable" at every k** (decided 14 Dec 2026): the labelled code or a ≈
  alternative counts, for top-1, top-3 and top-20 alike; strict values stay in
  metrics.json. Reason: strict top-3 next to acceptable top-1 let top-3 read below top-1.
- **The default stays b5 with judge_v4, no range list** (decided 14 Dec 2026). The range
  list left top-1 unchanged on a 30-line sample but changed 4 picks (vs ~5% run-to-run
  noise), cut coverage from 50% to 30%, and costs 52% more. The rule-based and LLM
  altered flags are within one line of each other on 5 lines: neither replaces the other.
- **Decision policy: τ_assign = the judge's medium or high; τ_review on the retrieval
  score** (decided 15 Dec 2026; `resolver.decide.policy.DEFAULT_POLICY`). A medium/high
  pick is ASSIGN. A low pick is REVIEW. NONE is REVIEW if retrieval's best score ≥
  0.0328 (exact value in code), otherwise NO_MATCH. Reasons: on dev the judge is wrong on
  2 of ~240 picks over 3 runs, so its levels don't separate right from wrong and isotonic
  or temperature scaling would fit nothing. The reliability table with exact bounds is the
  calibration. "Low" is the judge hedging (~1 line per run, where one error sits). The real
  loss is NONE on lines that have a code: retrieval separates those (AUC 0.80), and
  τ_review catches ≥ 80% of the ones a reviewer could fix (code in the top 3). No extra
  features, because there are no dev errors for them to fix. Evidence: `docs/calibration.md`.
  *(extended 2026-12-26: a missing-range check after ASSIGN, see below; both thresholds stay)*
- **The test result stands as published** (24 Dec 2026). Test was run once
  (`resolver.eval.final`, record `eval/final/test_run.json`, which refuses a second run).
  Precision missed the 98% target, and the headline says so. Reason: a number tuned after
  seeing test is a dev number. The v1 row on test was added afterwards because it's a
  free, deterministic baseline that nothing was tuned against.
- **£ figures use $1 = £0.80** (24 Dec 2026), a round rate stated next to every £ value.
  Reason: spend is metered in dollars and the project had no fixed rate.
- **The service never ASSIGNs a line the judge didn't answer** (decided 24 Dec 2026). With
  no judge answer (LLM failure, spent budget, nothing retrieved) the line is REVIEW or
  NO_MATCH on retrieval alone. Reason: the policy was calibrated on judge answers, and an
  exact code in the line scores 1.0 in retrieval, so passing that through `decide()` would
  ASSIGN outside what was calibrated.
- **The service's per-run LLM cap is per process** (decided 24 Dec 2026, the user's choice).
  One `LLMClient` for the server's lifetime: $1 until restart, then rules-only answers marked
  `fallback`. The $4 project cap is read from the spend ledger on every paid call, so it holds
  across restarts.
- **Test is a reusable benchmark, not a one-off** (decided 24 Dec 2026). Any frozen version
  (catalogue v2, a fine-tuned retriever, a new policy) can be scored on test next to
  earlier versions, under these rules:
  (a) the version is frozen on dev before it touches test;
  (b) test never chooses between candidates: dev picks the version, and test only
  measures it;
  (c) aggregates only, as now;
  (d) every use is logged (date, version, why) in a committed benchmark log, so the number
  of looks is visible;
  (e) a change *prompted by* a test result, such as a fix aimed at the 6 wrong test
  assigns, is also confirmed on a fresh held-out set, because test alone would flatter it.
  Reason: measuring doesn't use up a test set; acting on what you saw does. Keeping it is
  what makes versions comparable (the user's point). The phase 5 headline record stays
  frozen and is never re-run.
- **The v1 category labels are unverified** (24 Dec 2026). `Category` in
  `legacy/classifier/data/raw/final_labeled.csv` is mostly keyword-rule output: only 1,412
  of 7,587 lines (19%, the rule/model disagreements, in `to_label_labeled.csv`) were
  hand-checked, and quickly. There's no External Door class, so external doors sit in
  "Internal Door", and FD30 doors sit in "Other". Anything built on it calls it
  `v1_category` and treats it as a weak label, never ground truth. Reason: the user found
  many external doors in "Internal Door" while labelling, and the v1 audit measured the
  rules at 81%.
- **Non-door stages are ordered by number of lines, not revenue** (24 Dec 2026, the user's
  call). Reason: the product's value is time saved chasing codes, which scales with lines.
  By v1 category (unverified): Lock 25.0% of lines, Other 18.5%, Handle 14.9%, Hinge 9.0%,
  Fitting 5.0%, Delivery 2.5% (Internal Door 25.1%). So ironmongery (49% of lines, 16% of
  revenue) is the likely stage 2, then "Other". The family inventory confirms the order
  (24 Dec, gold lines left out: Lock 27.2%, Internal Door 20.0%, Other 18.6%, Handle 16.2%,
  Hinge 9.8%, Fitting 5.5%, Delivery 2.7%; ironmongery 53% of lines).
- **Delivery and fitting charges get no code** (24 Dec 2026, the user's call). It's enough to
  identify that a line is a delivery charge or a fitting charge: a family-level answer, with
  no catalogue and no code. Reason: these are services, not stock, so there's no code to chase.
  The family inventory should check that v1 "Fitting" really is fitting charges, and not
  hardware fittings filed under that name. *(Checked 24 Dec: 375 of 381 non-gold "Fitting"
  lines are labour by keyword, 99% of its revenue.)*
- **The backfill doesn't send gold lines to the LLM** (24 Dec 2026, the user's call). Gold
  lines (normalised text of any gold dev/test item, labelled or not) get a row with
  `gold_split` set and family columns only. Reason: every analysis leaves them out, and
  ~190 unlabelled gold texts were uncached, so resolving them would have pushed the run from
  $0.87 to $0.98 for no use.
- **Docker bind-mounts `.cache/llm` and `data/feedback`, not named volumes** (24 Dec 2026, the
  user's call). Reason: the container then shares the spend ledger (so the $4 project cap
  counts container runs), the LLM cache (known lines cost $0), and writes feedback where
  phase 7 reads it. A named volume would start with an empty ledger. The compose default is
  budget 0.
- **Phase 7 trains on weak labels plus reviewer feedback; dev only evaluates** (24 Dec 2026,
  the user approved `docs/learning_loop.md`). Weak labels are backfill ASSIGNs up to 31 Oct
  2023 (the dev period). Lines that match a gold line, nearly match one (≥ 90%), or match
  one once sizes are removed are dropped. Reasons: training on dev would use up the only clean
  tuning set, and later invoices are in the test period. Gains count only on dev gold.
- **Bi-encoder (MiniLM) first; cross-encoder only if there's room left** (24 Dec 2026). The
  judge's top 10 already holds the code on 94 of 96 dev lines, so the room is in the
  rules-only path and a shorter shortlist, not b5.
- **Promotion gate** (24 Dec 2026), on dev at $0 against b3 without dense: rules-only top-1
  improves by a one-sided sign test at p ≤ 0.05; b4 top-10 loses at most 1 line (from 94 of
  96); b4 top-5 doesn't drop (from 91). At most 4 configurations, all reported. "Not
  promoted" is a valid result.
- **Configuration 3 is learned fusion, not harder negatives or a cross-encoder** (24 Dec 2026,
  the user's choice). Reason: on 8 of the 13 top-1 misses the fine-tuned model alone ranks the
  right text first and rank fusion outvotes it. The gate rejected it (83 -> 87, +5 -1,
  p = 0.109), and the gate stays as approved: rank fusion without dense remains the default.
  The fourth configuration stays unused unless the user decides otherwise.
- **A promotion changes the rules-only retriever, not the service** (24 Dec 2026, the user
  approved). `resolver.retrieve.promoted` loads what the manifest names (eval system
  `b3_promoted`, and the gate's incumbent). The service and the published b3/b4/b5 rows keep
  today's retrieval. Reason: τ_review was set on today's score, and learned fusion scores on
  another scale, so b5 needs a paid dev run and a new τ_review first.
- **A retrain can't use a dev slot by accident** (24 Dec 2026, the user approved). The promote
  command refuses a model that isn't in the gate's record unless `--new-configuration` is given.
  Reason: new feedback changes the pairs, so the weights, and that would silently take slot 4.
- **Promoted files are an ONNX export within 1e-5 of torch, and have to pass the gate
  themselves** (24 Dec 2026). They stay in `data/learn/promoted/`, never committed. Reason: what
  gets used is the export, and fine-tuned weights can memorise invoice text.
- **Monitoring records hold nothing a caller typed** (25 Dec 2026, the user approved). No text,
  line id (the caller sets it), product codes (one may be typed in the line) or error messages.
  They're in `data/monitoring/` (gitignored, bind-mounted for Docker). A test pins the field
  list. Reason: the "no invoice text" rule has to hold for logs too.
- **Override rate = reviewed ASSIGN lines whose shown code was changed or rejected** (25 Dec
  2026, the user approved). Feedback now carries `code_shown`; ASSIGN feedback without it counts
  as unknown. A rate with no data is null, never 0. The backfill writes no records, so batch runs
  don't skew the service's metrics.
- **An ASSIGN whose named range is missing from the catalogue goes to REVIEW** (26 Dec 2026, the
  user approved). It applies only if the extraction says the range isn't in the catalogue *and* the
  name doesn't resemble the assigned product's range (word similarity below 70 of 100). Reason: in
  the drift test all 14 wrong codes had that flag and nothing used it. The simpler rule, without
  the resemblance test, was rejected: it blocked 2 correct dev codes, because a line says "Utah"
  and the catalogue says "Utah 3L". Measured from cached answers, the narrower rule blocks 14 of
  14 wrong drift codes, 0 of the other 56, 0 dev codes in 3 runs, and 2 of 983 backfill codes (both
  look wrong). Limits: it was narrowed after seeing those numbers, on one drift range, and it
  doesn't improve dev accuracy. The published test result describes the version without it.
- **What the repo says in public** (26 Dec 2026, the user approved). The company isn't named ("a UK door
  supplier"). `extract_v2.md` keeps the one example that matches an invoice line: it's an invented,
  generic line, and editing the prompt would invalidate every cached answer (about $1.50). README
  examples are recorded output, chosen to show each kind of answer, and one of them is a miss.
- **Precision is accepted as written up** (27 Dec 2026, the user's call). 93.1% on test against the 98%
  target stays the published result, with no fix planned. Reason: the miss is reported openly, and the
  time is better spent building.
- **The portfolio demo replays recorded answers** (27 Dec 2026, the user approved). `demo/` is a
  self-contained static page that the user will copy to their portfolio site. Example invoices are run
  through the real service once and the saved output is replayed, and the page says so. Reasons: visitors
  can't write a door line themselves, and a static page is free, instant and exposes no API key. The live
  reviewer page (`GET /`) stays as it is.
- **The demo's lines are invented but name real catalogue products** (27 Dec 2026, the user left the choice
  open). Reason: they read realistically, and "no invoice text in committed files" keeps holding.

## Status
- [x] Phase 0: repo hygiene, tooling, CI, PII guard, history purge
- [x] Phase 1: catalogue v1 (3,822 variants), gold sample, labelling app and guidelines
- [x] Phase 1: labelling, stopped at 155 dev / 153 test
- [ ] Phase 1: blind re-label of 50 items for agreement (≥ 1 week after labelling)
- [x] Phase 2: metrics, eval runner, baselines B0–B2, v1 classifier audit
- [x] Phase 2: labelling policy v2 (altered flag, external doors), applied to the
      schema, app, guidelines and labels
- [x] Phase 2: labelling policy v3 (pairs and bi-folds), applied to the guidelines,
      retrieval, judge prompt and labels
- [x] Phase 2: leaderboard v0 published to `docs/results.md` (13 Dec 2026)
- [x] Phase 3: size and line parser, PII scrubber, exact-code path, hybrid retrieval
- [x] Phase 3: exit check on the larger dev set. Recall@20 = 96.7% (target ≥ 95%)
- [x] Phase 4: LLM client, cache, budget guard, extract and judge prompts, b4/b5 matchers
- [x] Phase 4: first paid run (b4, b5 on dev; $0.075) and leaderboard v1 with cost and
      latency columns (13 Dec 2026)
- [x] Phase 4: judge prompt iteration, judge_v4 chosen (13 Dec 2026)
- [x] Phase 4: test-label audit (checks from dev label errors) before phase 5; dev and
      test re-check queues cleared (14 Dec 2026)
- [x] Phase 4: ablations: consistent top-k, judge variance (8 of 155 picks change across
      3 runs), range list in the prompt, altered flag rules vs LLM (14 Dec 2026)
- [x] Phase 4: local-model judge row (qwen2.5:3b, all 155 dev lines: 84.4% top-1,
      72 picks changed vs Haiku; 15 Dec 2026)
- [x] Phase 5: calibration, reliability table, precision–coverage curve, τ_assign and
      τ_review frozen (15 Dec 2026)
- [x] Phase 5: one-time test run and headline result (24 Dec 2026): 56.9% coded
      automatically at 93.1% precision (6 of 87 wrong; target 98% missed), 12.4% to review,
      NO_MATCH F1 82.7%, £0.46 / 1k lines; top-1 94.8%. In `docs/results.md`.
- [x] Phase 6: FastAPI service (`resolver.serve`: `/v1/resolve`, `/v1/feedback`, `/healthz`;
      24 Dec 2026)
- [x] Phase 6: reviewer page (`GET /`, `resolver/serve/static/`; 24 Dec 2026)
- [x] Phase 6: batch backfill into DuckDB + analytics notebook (24 Dec 2026): 7,587 rows,
      1,668 door lines resolved (0 fallbacks, $0.880): ASSIGN 58.9%, REVIEW 10.7%, NO_MATCH
      30.4%; assigned doors 74% oak / 20% white by quantity
- [x] Phase 6: Docker (24 Dec 2026): multi-stage CPU image (1.02 GB), `docker compose up`
      demo ($0 by default, bind-mounted LLM cache/ledger and feedback), CI job builds the
      image and runs `scripts/docker_smoke.sh`
- [ ] Test benchmark path for frozen versions (`resolver.eval.benchmark` + a committed
      benchmark log); retire `run --include-test`. Build when the first new version is
      frozen (catalogue v2 or phase 7).
- [x] Product family inventory ($0; backfill notebook, 24 Dec 2026). "Fitting" is fitting
      labour (98% of lines). Non-door-sized "Other" by line count: frames and linings 26%,
      fixings 14%, plates and signage 7%, seals 5%, architrave 5%, external doors 5%;
      door-sized lines (resolved as doors) are 21%
- [x] Phase 7: learning-loop design approved, pairs builder (405 examples, 1,215 triples) and
      CPU smoke run (0.64 min for 299 triples, 1.1 GB peak; 24 Dec 2026)
- [x] Phase 7: fine-tuned bi-encoder through the gate (24 Dec 2026): **not promoted**.
      Rules-only top-1 83 -> 82 of 96 (untuned MiniLM: 76); b4 top-5 91 -> 93, top-10 94 -> 94.
      2 of 4 dev configurations used
- [x] Phase 7: top-1 misses diagnosed; learned fusion built and gated (24 Dec 2026): **not
      promoted**. Rules-only top-1 83 -> 87 (+5 -1, p = 0.109); b4 top-5 91 -> 94, top-10
      94 -> 94. 3 of 4 dev configurations used
- [x] Phase 7: retrain → gate → promote command (`resolver.learn.promote`: manifest, ONNX
      export; 24 Dec 2026). Real run on configuration 3: **not promoted**, 83 / 94 / 91 unchanged
- [ ] Demo page for the portfolio site (`demo/`, recorded answers): built, waiting for the user's review
- [ ] README demo (GIF of the demo page), after the user approves the page
- [ ] Stage 2+ (non-door families, ironmongery likely first): order from the inventory, by
      lines. Each needs a catalogue, so it's blocked on open question 7. Stays after phase 7
      unless that answer arrives early.
- [x] Phase 8: monitoring (`resolver.serve.monitor`, `/metrics`, `/v1/metrics`; 25 Dec 2026)
- [x] Phase 8: simulated drift test (`resolver.analytics.drift`, `docs/drift_test.md`; 26 Dec 2026,
      $0.080): without Ely, NO_MATCH goes 35.6% -> 63.1% on the same lines (normal quarters
      21-41%), and 14 of 82 Ely lines are assigned to another range
- [x] Phase 8: missing-range check in the service (`resolver.decide.missing_range`, `policy_v2`; 26
      Dec 2026): 14 of 14 wrong drift codes go to REVIEW, no correct dev code lost
- [x] Phase 8: write-up (README, `docs/results.md`; 26 Dec 2026). README examples are recorded
      output since the API key was replaced the same day
- [x] Pre-publication checklist, part 1 (26 Dec 2026): no whole invoice lines in the committed files
      (`tests/test_no_invoice_text.py`), notebook outputs cleared, company not named
- [x] Pre-publication checklist, part 2 (26 Dec 2026): history rewritten in a separate copy (the user's
      choice): no invoice lines, company name or personal email in any commit
- [x] Published (26 Dec 2026): the GitHub repo was replaced with the rewritten copy, CI passed, and this
      folder is on the new history

## Open questions from the labelling notes (dev only)
These need a decision (via `/replan` where they change the plan):
1. ~~Altered doors~~: resolved 13 Dec 2026, base code + altered flag (see Decisions).
2. ~~External doors~~: resolved 13 Dec 2026, not_a_door (see Decisions).
   ~~Size the range doesn't come in~~: resolved 13 Dec 2026, split by cause (see Decisions).
3. **Catalogue gaps.** 26 of 155 dev lines are not_in_catalogue after policies v2 and v3
   (it was 43, but external doors moved to not_a_door and typo sizes to too_vague).
   Recurring groups: JB Kind ranges, FD30 plywood / paint-grade blanks, LPD legacy or
   missing variants, and Deanta missing variants. These feed catalogue v2. The user also
   found, during the 14 Dec audit, LPD products that exist but v1 lacks: the
   non-fire Black Ash Laminate Vancouver 5P at 762 (LAMBLAVAN30) and a glazed Oak
   Eindhoven at 686 (EINOAKGL27).
4. **Generic "any FD30" lines** (with or without a vision panel) are too_vague today. Should
   the system return a category-level answer for these instead of NO_MATCH?
5. **Fresh held-out set, for changes a test result prompted** (benchmark rule (e)).
   Candidate: invoices dated after the current test split. When and how big? Not needed
   until such a change is planned.
6. ~~Precision on test (93.1%) is below the 98% target~~: resolved 27 Dec 2026, accepted as written up
   (see Decisions).
7. **Suppliers and codes per family.** For each non-door family, which suppliers are on the
   invoices, and do they publish product codes? The user will ask someone. Without public
   codes, a family may only get family-level answers or synthetic keys (as Deanta doors did).
8. ~~Charges~~: resolved 24 Dec 2026, delivery and fitting are identified as charges, with
   no code (see Decisions). Stage order is also settled: by lines.
9. **Door lines the extraction calls external or not a door** (backfill, non-gold): 77
   external and 55 not a door of 1,668. 40 of the external ones and 31 of the non-doors are
   filed as v1 "Internal Door". Almost all of them end up NO_MATCH or REVIEW (1 assigned), so
   the policy already holds them back. Worth using `is_door`/`external` as a router signal
   when stage 2 adds the family router; no action needed now.
10. **Confirm learned fusion on new labels?** It missed the gate with 5 fixed and 1 broken.
   96 lines give little power, and dev prompted the idea, so only new labelled lines can settle
   it. **Yes, but later** (the user, 24 Dec 2026): 95 of the 250 dev items are unlabelled.
   Before labelling, agree how the new lines will be scored (weights frozen as they are, new
   lines counted separately from the 96 that prompted the idea). New dev labels also change
   the 83 / 94 / 91 that `resolver.learn.gate` checks. Part 4 is done, so this can start
   whenever the user wants to label.

11. ~~Hold back a line whose named range isn't in the catalogue?~~: resolved 26 Dec 2026, yes, with
   a resemblance test (see Decisions).

## Next task
**Build the demo page (`demo/`).** Built 27 Dec 2026 (criteria 1-3 met, $0.011); **waiting for the user to
look at it and ask for changes or approve it** (criterion 4). Then tick it and make the README GIF.
To look: `uv run python -m http.server 8791 --directory demo`, then http://localhost:8791.
A standalone page for the user's portfolio site: it introduces the product, says how to use it, and shows
example invoices. Out of scope: CSV, Xero, ironmongery, the live reviewer page.
1. Write about 3 example invoices (about 25 lines in all). Lines are invented, name real catalogue
   products, and include some that aren't doors. Customers and prices are invented too.
2. Record the service's answers with a script that uses `Resolver`, and save them for the page to replay.
   Don't swap lines to hide mistakes.
3. The page: intro, how to use it, an invoice picker, and an invoice table (Item, Description, Qty, Price,
   Amount) in our own styling. "Find codes" fills Item: ASSIGN shows the code, REVIEW offers the options,
   NO_MATCH says so. An info button gives the reason, using only what the service returned.
4. The page says that the invoices are invented and the answers recorded.

Done when:
1. The page works from a plain static server, on desktop and mobile widths, and with a keyboard.
2. The examples show ASSIGN, REVIEW and NO_MATCH, including at least one miss.
3. A test checks that every answer shown is the recorded service output.
4. The user has looked at the page and approved it.

Gotchas:
- Demo: after changing `demo/invoices.json`, run `uv run python scripts/record_demo.py` (cached lines are
  free). Never edit `demo/answers.js` by hand. A miss stays on show, marked "Wrong answer".
- **The repo is public: every push is published.** Run the tests here before pushing, because the
  invoice-text test skips in CI. Commit with the GitHub no-reply address (set in this repo's config).
- Commit hashes quoted from before 26 Dec 2026 don't exist in the public repo: every hash changed.
- `tests/test_no_invoice_text.py` scans the files as they are now, not old commits. `find_lines` and
  `searchable` in it can be reused on `git show` output. It prints files and line numbers, never
  text, because some lines are from the test period. New test examples: use an invented range
  ("zorvan") unless the test needs a real one.
- `resolver.eval.final --dry-run` refuses to run now that the test record exists. To check the dev
  numbers, use `resolver.eval.run --system all --with-llm` with
  `RESOLVER_LLM_BUDGET_PER_RUN_USD=0` and no `--publish`.
- `docs/results.md`: hand-written text goes between the `notes` markers. Everything else there is
  rewritten by the publish commands.
- Policy versions: the missing-range check is in `Resolver` only. `resolver.eval` (calibrate, final,
  run) still measures `policy_v1`, on purpose. The backfill database is v1 too: 2 of its 983 ASSIGNs
  would now be REVIEW, and re-running the backfill doesn't update stored rows.
- Drift test: `uv run python -m resolver.analytics.drift [--dry-run]`. A re-run is $0 (cached) and
  keeps the hand-written notes below the marker in `docs/drift_test.md`. Changing the catalogue's
  range names changes the extraction prompt, so every line has to be paid for again.
- Scripts outside the repo that import `resolver.analytics` or `resolver.gold.sample` need
  `PYTHONPATH=.` (they import `legacy`).
- Tests: run core, `tests/serve tests/analytics` and `tests/learn` as parts. Don't overlap
  them with mypy or `tests/learn`: with little RAM, 30 s parts took 2-3 minutes.
- Monitoring: `create_app(resolver, feedback_path, monitor_path)`: tests must pass both paths, or
  they write to the real `data/`. `Resolver.resolve_traced` returns the answer and its cost and
  timing; only the app records it. Delete records made while testing by hand, as with feedback.
- `/metrics` was checked in headless Edge at budget 0 (`msedge --headless --screenshot=...`),
  because the Chrome extension wasn't connected.
- `scripts/docker_smoke.sh` uses port 8765; if a local server holds it, run with `PORT=8799`.
- Phase 7: `uv sync --group learn` installs torch (0.8 GB). `uv run python -m
  resolver.learn.pairs` writes `data/learn/pairs.jsonl`; `uv run --group learn python -u -m
  resolver.learn.train` trains (about 1.4 min per epoch, resumes when re-run; `--limit 48
  --epochs 1` is a smoke run). Checkpoints and `selection.json` are in `data/learn/models/`
  (gitignored; fine-tuned weights can memorise invoice text, so never commit them).
- Learned fusion: `uv run --group learn python -u -m resolver.learn.fusion` trains 5 fold models
  (about 7 minutes in all, resumes) and writes `data/learn/models/fusion.json`; pass it to the
  gate with `--fusion`. The weights only work with the bi-encoder they name.
- The whole loop: `uv run --group learn python -u -m resolver.learn.promote` (resumes; with
  everything trained it only re-scores). It must run from the repo root (`legacy` is imported).
- Run torch jobs alone. The ONNX parity test (`tests/learn/test_promote.py`) takes about 40 s by
  itself and took 4.5 minutes next to mypy and the other tests. It skips where `learn` isn't
  installed, CI included, so run it locally after touching the export.
- Gate: `uv run --group learn python -m resolver.learn.gate --label ... --model <path>`. It
  records each model in `docs/learning_gate.json` and refuses a fifth. It stops if today's system
  no longer scores 83 / 94 / 91 (a changed dev label or catalogue would do that).
- `query_text` leaves "mm" behind from "1981mm". It's frozen retrieval, so it stays; use
  `size_free_key` to compare wordings.
- RAM is tight (7.6 GB, often < 1 GB free). Claude Code stops background jobs under memory
  pressure: keep jobs resumable, and use `python -u` for visible progress.
- Docker: `docker compose up` (port taken? `RESOLVER_PORT=8080 docker compose up`); the
  user's other project often holds port 8000. `bash scripts/docker_smoke.sh <image>` is
  CI's check. The image (1.02 GB) carries ~350 MB the service never imports (scipy and
  scikit-learn, onnxruntime, duckdb). Trimming it would mean optional extras: optional,
  user's call. Docker Desktop has to be running (the user starts it).
- One decision per line is `Resolver.resolve` (`resolver.serve.service`); don't re-derive it.
  Fallback lines never ASSIGN (Decisions, 24 Dec 2026).
- Backfill: `uv run python -u -m resolver.analytics.backfill [--dry-run] [--cap 1.20]` writes
  `data/backfill.duckdb` (gitignored). It's resumable and re-tries fallback rows. Use `-u`
  in the background, or progress lines are buffered. The notebook runs with
  `uv run --group notebooks jupyter nbconvert --to notebook --execute
  notebooks/backfill_analytics.ipynb --output-dir <scratch>`; never commit outputs (a test
  checks). DuckDB allows one writer: don't open the file while the backfill runs.
- Nothing with invoice text is committed: DuckDB under `data/`; notebook outputs cleared; the
  PII guard runs in pre-commit.
- The reviewer page is served from `src/resolver/serve/static/` and builds the DOM with
  `textContent` only (a test bans innerHTML and similar). Browser-checked on 24 Dec with
  the server run at `RESOLVER_LLM_BUDGET_PER_RUN_USD=0` (rules-only, $0).
- The service writes feedback to `data/feedback/feedback.jsonl`; any feedback written while
  testing by hand should be deleted, so phase 7 trains on real reviews only.
- Test is a reusable benchmark (Decisions, 24 Dec 2026), but this task doesn't touch it.
  The phase 5 record (`resolver.eval.final`) is frozen and refuses re-runs. Don't use
  `run --include-test`: it re-fits a threshold and writes test line text to `eval/runs/`.
- Environment: `uv sync` rebuilds `.venv` (rebuilt 24 Dec after the folder move). The label
  app needs `uv sync --group tools` (Streamlit), as plain `uv sync` removes it. After
  moving the folder, run `uv run pre-commit install` or commits fail with "pre-commit not
  found".
- Spend is $1.539 of the $4 cap ($1 per run by default). The backfill cost $0.880, the test
  run $0.087, the drift test $0.080. The Anthropic Console is ground truth (one ~$0.0004 call from the first paid run isn't in the ledger).
- Judge noise: the pick changes on 8 of 155 dev lines between runs, so a difference worth
  less than ~5% of lines is noise.
- Cache tags: `LLMJudgeMatcher(cache_tag=...)` re-asks the judge without touching the
  default answers. `rerun1` and `rerun2` exist for judge_v4 on all dev lines.
- The local judge (qwen2.5:3b, Ollama) needs ~2.2 GB free RAM. With ~0.7 GB free it swapped
  (126 s/line), and Claude Code killed background runs for low memory. Its 5-line timing
  check changed 4 of 5 picks vs Haiku.
- judge_v2 and judge_v4 prompt files and schemas must not change (cached answers). Prompt
  examples must be synthetic. Haiku 5.5 thinking counts toward `max_tokens` (2048; don't
  lower it).
- Publish the leaderboard with `uv run python -m resolver.eval.run --system all --with-llm
  --publish`; it keeps the ablations section, which `resolver.eval.ablations --publish`
  rewrites.
- No test labels or test notes are read. Dev only. `resolver.gold.recheck --split test`
  prints counts only and refuses `--show`; keep it that way.
- The Streamlit label app doesn't reload changes in `src/`, so restart it after editing
  `resolver.*`.
