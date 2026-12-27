# LOG

## 2026-10-14 · Phases 0–4 (backfilled from git history)
Did: Restructured v1 into `legacy/` and purged invoice PII from git history. Built packaging,
CI and the PII guard (phase 0). Built catalogue v1, the gold sampler and the labelling app
(phase 1), then the eval harness, baselines B0–B2 and the v1 classifier audit (phase 2).
Added the size and line parser, PII scrubber and hybrid retrieval (phase 3), and the
budget-guarded LLM extraction and judge with fake-API tests (phase 4 infrastructure).
Decided: CPU only; LLM core with a £10 cap; synthetic Deanta keys; catalogue v1 frozen;
embeddings kept only as an ablation (they hurt top-1 within size gates).
Next: label more of the gold set; parser numbers were tuned on 20 dev lines and need
re-checking.

## 2026-11-27 · Labelling (backfilled from label timestamps)
Did: The user labelled the gold set up to 155 dev / 153 test unique items.
Decided: —
Next: check the Phase 3 numbers on the larger dev set.

## 2026-12-13 · Project setup recap + dev re-check
Did: Added PLAN.md and LOG.md (the project predates the convention). Re-ran the free
baselines on 155 dev items:
B1 v1 matcher top1 69.2 / top3 79.1 / top20 89.0;
B2 BM25 58.2 / 78.0 / 91.2;
B3 hybrid no-dense 82.4 / 86.8 / 96.7;
B3 hybrid + dense 74.7 / 85.7 / 97.8.
Phase 3 exit (Recall@20 ≥ 95%) holds. No-dense stays the best top-1, and dense still hurts
it. Read the dev labelling notes; recurring themes are recorded as open questions in PLAN.md.
Decided: proceed with 155 / 153 labels; test notes are never read (leakage).
Next: settle the labelling policy (altered / external / missing size), fix the dev labels,
publish leaderboard v0.

## 2026-12-13 · Replan: labelling policy v2 (altered flag, external doors out of scope)
Did: No code. Impact check: the guidelines' "altered means bespoke_size" rule and
judge_v1's "NONE if altered" rule are superseded. Rework is needed in the `GoldLabel`
schema, the label app, the guidelines, the judge prompt (v2) and the eval scoring.
Retrieval already uses the ordered size. No paid LLM calls had been made, so nothing is
lost.
Decided: altered doors with an identifiable base door get the base code plus
`altered=true`; bespoke_size is kept for made-to-measure only. External doors are
not_a_door. The label app gets a re-check queue so test items can be re-labelled without
Claude reading them.
Next: the missing-size rule (user's call), then implement policy v2 and publish
leaderboard v0.

## 2026-12-13 · Labelling policy v2: implementation
Did: Added the missing-size rule (split by cause; user's call). Updated the guidelines
(altered doors, NO_MATCH reasons, re-check queue). Added `GoldLabel.altered` (old records
default to False) and `POLICY_V2_DATE`. Added `ParsedSizes.made_to_measure` and an
`.altered` property. Built a re-check queue (`resolver.gold.recheck`) with sidebar buttons
in the label app, plus an Altered checkbox and validation. Moved prompts to `extract_v2`
(new `made_to_measure` field) and `judge_v2` (altered means the base door). LLM matchers
expose `predict_altered`. The eval scores altered P/R/F1 on match lines, adds a
`match_altered` slice, and the leaderboard gets an Altered F1 column. Fixed a bug the
tests found: "made to fit" was treated as bespoke, and now "made to" needs a size after
it. Verified: 178 passed, 3 xfailed; ruff and mypy clean; b3 no-dense dev numbers
unchanged (82.4 / 86.8 / 96.7).
Decided: the altered flag comes from extraction, not the judge. The judge picks a code,
and extraction already reads the alteration, so adding it to the judge would duplicate
the judgement.
Next: the user works through the re-check queues (dev 51, test 59), then publishes
leaderboard v0.

## 2026-12-13 · Replan: labelling policy v3 (pairs and bi-folds)
Did: No code. The user finished both v2 re-check queues and pushed to GitHub. The user
reported that pairs and bi-folds have no separate listing. Checking catalogue v1 showed
that holds for Deanta (0), but LPD (62 pairs, 19 bi-folds) and XL Joinery (14, 26) sell
them as their own coded products, with pairs listed at combined width. Impact: guideline
rule 6 and judge_v2's pair rule are superseded. Retrieval gives single doors −2 on pair
lines, which goes against Deanta labels. A pair/bifold re-check queue is needed.
Decided: use the supplier's pair or bi-fold code when one exists for that range and size;
otherwise use the single door code (two doors on a line is quantity).
Next: implement v3, then the user works through the v3 queue, then leaderboard v0.

## 2026-12-13 · Labelling policy v3: implementation
Did: Rewrote guidelines rule 6 for pairs and bi-folds. Retrieval now penalises only a
*different* set type on pair/bifold lines, not single doors. Updated judge_v2 in place
(it has never been sent, so there's no cache to invalidate). The re-check queue has
per-policy dates (`POLICY_V3_DATE`) and a pair/bifold reason. Added tests: Deanta pair
at leaf size → single, LPD pair at combined width → pair code, bifold → bifold code,
plus the queue. Verified: 182 passed, 3 xfailed; ruff and mypy clean. b3 no-dense dev is
82.8 / 87.1 / 96.8, which includes the user's v2 re-labels.
Decided: —
Next: the user works through the v3 queue (dev 7, test 6), then leaderboard v0.

## 2026-12-13 · Leaderboard v0
Did: The user worked through the v3 queue; both queues are empty. Wexford confirms the
rule: LPD sells only single Wexford doors, so a Wexford bi-fold line is single doors.
Published `docs/results.md` (dev, n=155): hybrid no-dense 81.9% top-1 [73.2, 89.4] /
86.2% top-3 / 95.7% top-20; hybrid + dense 74.5 / 85.1 / 96.8; BM25 58.5 / 78.7 / 91.5;
v1 matcher 69.1 / 78.7 / 88.3; rule-based altered F1 75.0%. The `publish` text no
longer says "labelling in progress", and it now explains that NO_MATCH F1 is the
"always NO_MATCH" value while coverage is 0%. Dev outcomes are now: 94 match (5
altered), 26 not_in_catalogue, 20 too_vague, 11 not_a_door, 4 bespoke_size.
Tests: 182 passed, 3 xfailed.
Decided: none.
Next: the first paid run of b4 and b5 on dev, then leaderboard v1 with cost columns.

## 2026-12-13 · First paid LLM run + leaderboard v1
Did: Ran b4 and b5 on all 155 dev items, both with 0 fallbacks. Spend is **$0.0752**
($0.0282 extraction, $0.0458 judge, plus $0.0012 from the crashed first attempt), against
a $0.50 limit. One more billed call from that attempt (about $0.0004) isn't in the ledger.
The first attempt crashed on line 4. Haiku 5.5's adaptive thinking counts toward
`max_tokens`, so at 512 the JSON was cut off. The SDK's `parse()` then raised a pydantic
error *before* usage was recorded, and that error wasn't one of the fallback types. Fixes:
the client now calls `create()` with `output_config.format` (`anthropic.transform_schema`),
records usage first, checks the stop reason, then validates. Invalid JSON is now an
LLMError. Both prompts use `max_tokens=2048`. Answers are read from text blocks by type,
after any thinking blocks. Haiku 5.5 prices in `budget.py` checked against the pricing
page: correct. Cost and latency are now cache-independent: each cache entry stores its
call's cost and API time, and hits replay them. So b5 counts its shared extractions, and a
cached re-run reproduced the same $ and ms/line at $0 actual spend. Added `--with-llm`
to `--system all` and a `$ / 1k lines` column. Leaderboard v1 (dev, n=155):
b5 88.3% top-1 [81.4, 94.3] / 92.6% top-3 / 97.9% top-20, $0.477 per 1k lines, 4.1 s/line;
b4 85.1 [77.4, 92.3] / 90.4 / 97.9, $0.182, 1.9 s/line; b3 no-dense 81.9 / 86.2 / 95.7.
Coverage is still 0% at 98% precision. LLM altered F1 is 72.7%, against 75.0% for the
rules, on 5 altered lines.
Failure groups, from b5's 11 top-1 misses on the 94 dev match lines (b4 had 14; the judge
fixed 4 and broke 1):
- Judge error, 4: Galway bi-fold (judge chose NONE, though policy v3 says single door);
  Melbourne (picked oak over the grey/ash finish, which b4 had right); Montreal light grey
  (LPD laminate over Deanta); Tribeca black (NONE with the gold in the top 5).
- Extraction error, 1: Coventry "fd" was not read as a fire door, so the FD candidates
  ranked low.
- Retrieval miss, 2: a textured 6-panel line with no range name (gold not in the top 20);
  an oak shaker 4-panel line with no size (a Victorian shaker range ranked above the gold).
- Label question, 4: Coventry prefinished (the LPD gold, but a Deanta Coventry also
  fits); Mexicano white primed labelled FD60, though the line doesn't say fire rating; a
  Carini line that says prefinished but is labelled unfinished; an oak shaker architrave
  line with no size, labelled as a 762 door.
- Judge on the 61 NO_MATCH lines: chose NONE on 42 and picked a code on 19 (2 high,
  13 medium, 4 low). By reason: not_in_catalogue 8 of 26, too_vague 6 of 20, not_a_door
  4 of 11, bespoke_size 1 of 4. These picks are what blocks 98% precision.
Tests: 188 passed, 3 xfailed; ruff and mypy clean.
Decided: none (bug fixes only, no prompt changes, per the task).
Next: the user settles the 4 dev label questions, then judge_v3 prompt iteration.

## 2026-12-13 · Dev label corrections from the paid-run failures
Did: The user settled the 4 label questions. Three were changed in the app: Coventry
prefinished gets the Deanta code as an alternative; the Mexicano line becomes the
standard white primed door, still altered, with no FD60 alternative; the architrave line
becomes not_a_door. Claude appended the fourth, with the user's approval: the Carini
line becomes the prefinished code. Cause: the label app's search couldn't surface it.
With the whole line as the query, the right code ranked 868th, and the app shows 15. The
range name was misspelled, and LPD writes "Pre Finished" as two words where the line
says "prefinished", so every Deanta "prefinished oak" door outranked it. An audit of the
other 43 dev lines that say prefinished found no other label with a non-prefinished
code. Re-scored from the cache at $0 (dev n=155; now 93 match, 62 NO_MATCH):
b5 92.5% top-1 / 94.6% top-3 / 98.9% top-20; b4 89.2 / 92.5 / 98.9;
b3 no-dense 86.0 / 88.2 / 96.8; v1 matcher 69.9 / 79.6 / 88.2.
Failure groups now: judge error 4 (Galway bi-fold, Melbourne, Montreal, Tribeca),
extraction error 1 (Coventry "fd"), retrieval miss 2 (textured 6-panel, oak shaker
4-panel with no size), label question 0. The judge picked a code on 19 of 62 NO_MATCH
lines (2 high).
Decided: none.
Next: judge_v3 prompt iteration.

## 2026-12-13 · Label app search fix + judge prompt iteration (judge_v3 to v5)
Did: Label app search (`resolver.gold.search`): "pre finished" / "un finished" are
normalised on both sides, ties break towards the line's width, and the default query is
the first line only. The user's "carini prefinished" query now puts the right code first
(it was 667th). Judge: v2's cached reasons were replayed at $0 (budget 0, so any cache
miss is refused). They showed the judge naming a conflict and picking anyway, guessing
when no range is named, and misreading thickness, bi-folds and colour. Four paid runs,
all 155 dev lines, 0 fallbacks, $0.257 in all (total project spend $0.332):
- v3 ($0.061): any stated conflict means NONE; thickness never disqualifies; colour
  words; pairs and bi-folds judged within the named range; external cues ("hardwood",
  "door and frame"); reason written before the choice. Top-1 rose from 92.5 to 94.6;
  NO_MATCH picks fell from 19 to 4 (none high); coverage at 98% rose from 0 to 18.1%.
  Fixed: Galway bi-fold, Melbourne grey, Coventry "fd". New miss: a Galway line with a
  trimmed height.
- v4 ($0.065): material must match (ash isn't oak; laminate only if stated); an exact
  stock width with a slightly shorter height is a trimmed stock door. Top-1 95.7
  [90.7, 99.0]; coverage 20.0%; NO_MATCH picks 3, none high.
- v5 ($0.066): the trim rule excludes stated stock heights. Not adopted: top-1 94.6,
  coverage back to 0%. The Montreal 686 line (supplier label in question) flipped to a
  wrong *high*-confidence pick, and an unrelated line flipped to NONE (run-to-run noise).
- Before committing: the v3-v5 prompts quoted dev-line fragments as examples (a range
  misspelling, two generic-door phrases, a trimmed size), and v2's alteration example
  matches a dev line. That breaks "no invoice text in committed files". v4's examples
  were rewritten as synthetic ones and re-run ($0.064): **same 4 misses, NO_MATCH picks 2
  (none high), top-1 95.7%, but coverage 0%**. The only change is the Montreal 686 line,
  from medium to high confidence. This synthetic v4 is the committed default. v3 and v5
  were deleted (numbers above only). v2's file is unchanged, so its frozen row stays
  valid; its example can be replaced when v2 is retired.
Lesson: on 155 lines, coverage at 98% precision is decided by single high-confidence
answers, and small prompt wording changes move them. Don't tune prompts against
coverage; phase 5 calibration has to handle it.
v4's 4 remaining misses: the oak shaker line with no size (NONE is reasonable); the
Montreal 686 supplier label; Tribeca (the catalogue says prefinished, the line says
primed); textured 6-panel (a retrieval miss). Cost went from $0.48 to $0.59 per 1k lines,
because the reason now comes before the choice (more output tokens).
Label questions for the user (dev, label-app item numbers): #131 and #256, the Montreal
light grey lines, labelled with different suppliers, though neither line names one (rule
5: ✔ + ≈); #85, a Ravello line labelled not_in_catalogue although the Deanta Ravello
prefinished glazed 686 is in catalogue v1; #269, Cambridge 726 x 2040 labelled too_vague
("size doesn't exist"), though catalogue v1 lists it; #264, Tribeca "primed black": is
the solid Black Tribeca really only prefinished?
Tests: 195 passed, 3 xfailed; ruff and mypy clean.
Decided: judge_v4 (synthetic examples) is the default b5 prompt; judge_v2 stays as the
frozen comparison row. Prompt examples must be synthetic.
Next: the user settles the 4 label questions (5 items), then the phase 4 ablations.

## 2026-12-13 · Dev label corrections, batch 2
Did: The user settled the label questions, and Claude appended the labels. Both Montreal
light grey lines (#131, #256) now accept either supplier (✔ + ≈, unsure). Ravello #85 is
now the oak prefinished glazed 686, with the light ash grey as ≈ (unsure); it was
not_in_catalogue. Cambridge #269 is now the white 726 x 2040 x 40 (sure; it was
too_vague). The user confirmed Tribeca #264: the only Black Tribeca sold is
prefinished, so the label stands and the judge's NONE is a judge error. #85 and #269
were probably missed because of the label-app search blind spot (fixed the same day).
Re-scored at $0 (dev n=155, now 95 match / 60 NO_MATCH): b5 (judge_v4) 96.8% top-1;
**coverage 51.0% at 98% precision** (threshold 0.4, so any judge pick is assigned; 79 of
155 lines assigned, 0 wrong); NO_MATCH F1 88.2% (recall 100%, precision 78.9%: 16 match
lines held back for review). b5 with judge_v2: 93.7%, coverage 0%. b4 90.5%,
b3 no-dense 87.4%.
Caveats: 0 errors in 79 assigned lines bounds precision at about 96% or better (95%,
rule of three), not 100%. Dev is optimistic: the prompt was tuned on dev, and labels were
corrected where the model disagreed, but not where it agreed with a possibly wrong
label. Top-3 is *strict* (labelled code only) while top-1 is *acceptable* (≈ counts),
so top-3 can now read below top-1 (95.8 vs 96.8). That's a pre-existing metric quirk.
Hardware for the local-model ablation: i5-10210U (4 cores, 8 threads), 7.6 GB RAM, no
GPU, Ollama not installed.
Decided: none (label fixes only).
Next: the ablations task in PLAN.md; the user to decide on a test-label audit and on
"invoice text in committed files" (both would be plan changes).

## 2026-12-13 · Replan: test-label audit before the ablations
Did: No code. Impact check: no decision contradicted. "Test labels are never read for
anything but counts" still holds, because code flags and the user reviews, as with the
v2/v3 queues. No rework; the task extends `resolver.gold.recheck` and the app's queue.
The ablations slip one task (moved unchanged to "Queued after the next task"). The user
proposed a subagent to audit test; Claude recommended deterministic checks instead, as
they are reproducible, auditable and need no model to read test text. The user agreed.
The user is fine with a local model for the ablation, CPU only.
Decided: test labels are audited by model-independent checks (finish conflict, NO_MATCH
despite a catalogue hit, missing second-supplier ≈, unstated fire rating), never by
model predictions, so the final test score isn't biased upwards.
Next: implement the checks, validate them on dev, then the user clears the test queue.

## 2026-12-14 · Test-label audit (audit v1)
Did: Added four model-independent label checks to `resolver.gold.recheck` (`audit_flags`,
`AuditCatalogue`; `AUDIT_V1_DATE` in schema.py): finish conflict, NO_MATCH with a
catalogue hit, missing second-supplier ≈, unstated fire rating. They use only the line,
the label and catalogue v1. A range counts as named when all its identifying words are in
the spell-corrected line; stated colour, glass, material, finish, fire rating and panel /
light count must fit; for NO_MATCH hits the trade convention applies (unstated glazing,
fire and pair mean solid, non-fire, single); laminate only if stated, except between
suppliers. CLI: `uv run python -m resolver.gold.recheck --split dev [--show]`; `--show`
is refused for test. The label app's queue and warning include the audit; guidelines
explain it. Tests: `tests/gold/test_recheck.py` (synthetic catalogue and lines).
Dev tuning: the first run flagged 15 dev labels; 12 were false alarms (mostly products in a
colour other than the one the line states, plus bi-folds, glazed and laminate variants). Final dev run: 3
flags. Per check: finish conflict 1 (false alarm: Tribeca #264, the user had confirmed
only prefinished exists); NO_MATCH hit 1 (real: #169 is the LPD oak Vancouver 5P 762);
second supplier 1 (real: #279 gets the Deanta Coventry FD30 as ≈); unstated fire 0.
Recall, by re-running the checks on superseded dev label versions: 9 of 9 known errors of
these types caught (Galway bi-fold, 2 Ravello, Cambridge, Carini, Mexicano FD60, Coventry
#64, both Montreal light grey).
Test (counts only): 10 of 153 labels flagged: finish conflict 3, NO_MATCH hit 5, second
supplier 0, unstated fire 2. The user cleared the queue.
App bug found while clearing: a saved ✓/≈ code that wasn't a candidate or search hit
had no checkbox, so re-saving dropped it. Re-saves had dropped codes on 1 dev and 5 test
labels. Fix: saved codes are always shown, and `dropped_on_resave` queues codes dropped by
the first post-audit save until saved again. The user reviewed them: all but one drop were
intentional (the dev #279 LPD ≈ was restored).
Catalogue v2 gaps the user found: LAMBLAVAN30 (non-fire 762) and EINOAKGL27.
Re-published dev from the cache at $0 (0 API calls; total spend still $0.332). Dev n=155 is
now 96 match / 59 NO_MATCH: b5 95.8% top-1, 51.0% coverage at 98% precision, NO_MATCH F1
87.4%; b4 89.6%; b3 no-dense 86.5%; b5 judge_v2 92.7%.
Tests: 216 passed, 3 xfailed; ruff and mypy clean.
Decided: a product missing from catalogue v1 is never a label; use the nearest catalogue
code as unsure and record the gap for catalogue v2.
Next: phase 4 ablations (top-k metric consistency, local-model judge, judge variance).

## 2026-12-14 · Phase 4 ablations
Did: Top-k is now "acceptable" at every k (labelled code or ≈), with strict kept in
metrics.json; b5 top-3 went from 94.8% to 95.8%, so it no longer reads below top-1. The
leaderboard was re-published from the cache with the paid budget set to $0 (every answer a
cache hit, so the untagged cache keys are unchanged). Added `cache_tag` to
`LLMClient.structured()` (re-asks without touching the default answer), `OllamaClient`
(`resolver.llm.local`: a local model with the same interface, schema-constrained, cached,
$0), a separate `judge_llm` and `name` on `LLMJudgeMatcher`, prompt `judge_v4_ranges`
(judge_v4 plus all 310 catalogue range names), and `resolver.eval.ablations`, which
writes an Ablations section to `docs/results.md` that `run --publish` keeps. Installed
Ollama and qwen2.5:3b (the user approved). Added httpx as a direct dependency.
Results (dev):
- Run-to-run variance, judge_v4 x3 (same extraction): the pick changed on **8 of 155**
  lines and only the confidence on 18 more. Top-1 95.8 / 94.8 / 93.8; coverage at 98%:
  51.0 / 52.3 / 51.0.
- Range list in the prompt (30-line sample, seed 0): top-1 95.2% (same as b5 on those
  lines); 4 of 30 picks changed; coverage 50% → 30%; NO_MATCH F1 75% → 60%;
  $0.93 vs $0.62 per 1k lines. Not adopted.
- Altered flag: rules P 100% / R 60% / F1 75.0%; LLM P 66.7% / R 80% / F1 72.7%; 5
  altered lines; the flags disagree on 3 match lines. Reported, not tuned.
- Local judge (qwen2.5:3b, Q4, CPU): a 5-line timing check gave ~126 s/line (only ~0.7 GB
  RAM was free, so it swapped) and changed 4 of 5 picks vs Haiku. The user chose a 30-line
  sample. Claude Code stopped both background runs for low memory, so the user will run
  the local judge overnight.
Spend: $0.153 this task (variance $0.131, range list $0.022); total $0.486 of $4.
Problem: the label app held `.venv` open during `uv add httpx`, which half-removed the
editable install. `uv sync` later failed with "Access is denied" on dist-info licence
folders. Workaround: `PYTHONPATH=src uv run --no-sync`. Fix in PLAN.md gotchas.
Tests: 230 passed, 3 xfailed; ruff and mypy clean.
Decided: top-k is acceptable at every k. The default stays b5 / judge_v4 (the range list
costs coverage and money for no top-1 gain; altered flags tie within noise).
Next: the local-judge row (user's overnight run, then publish from the cache), then phase 5
calibration.

## 2026-12-15 · Local-judge row + phase 5 calibration
Did: The user's overnight local-judge run finished (155 dev lines cached, 0 fallbacks).
Published from the cache at $0: qwen2.5:3b judge 84.4% top-1 (Haiku 95.8%), 72 of 155
picks changed, 0% coverage at 98%, ~56 s/line. Phase 5: replayed the 3 cached judge_v4
runs with a $0 budget. Reliability over 465 answers: high 79/79 right, medium 157/158,
low 1/2, NONE 226 (49 on lines that have a code). Retrieval's best score separates the NONE
lines that have a code from true NO_MATCH lines (AUC 0.80), and 13 of 17 have the code in
the top 3. Added `resolver.decide` (policy: ASSIGN / REVIEW / NO_MATCH; calibration:
reliability, exact Clopper-Pearson bounds, τ_review choice, outcomes).
`LLMJudgeMatcher.retrieval_score()` keeps the pre-judge score. Added
`resolver.eval.calibrate`, which writes `docs/calibration.md` and
`docs/figures/precision_coverage_dev.png`, and warns if the frozen policy drifts. Tests in
`tests/decide/`. Under the frozen policy (dev, runs default / rerun1 / rerun2): ASSIGN
50.3 / 51.6 / 51.0%, wrong 0 / 0 / 1, precision lower bound 96.2 / 96.3 / 94.1%; REVIEW
~25 lines; 3–4 lines with a code lost to NO_MATCH; NO_MATCH F1 86.5–87.3%. Fixed the
garbled characters in the 2026-12-14 entry. Also wrote the user an interview briefing
(Claude Doc, not in the repo).
Spend: $0 (total still $0.486).
Tests: 237 passed, 3 xfailed; ruff and mypy clean.
Decided: τ_assign = medium or high; τ_review = 0.0328 on the retrieval score of NONE lines
(≥ 80% of fixable lines reviewed); no isotonic, no extra features (reasons in PLAN.md).
Next: the one-time test run under the frozen policy, and the headline result.

## 2026-12-24 · Phase 5 exit: the one-time test run
Did: The project folder had moved. The GitHub remote was unaffected, and local `main` matched
GitHub. Rebuilt `.venv` (deleted, `uv sync`), which fixed the damaged-venv gotcha. Added
matplotlib to the dev group (calibrate imports it; only the legacy extra had it).
Reinstalled the pre-commit hook, which still pointed at the old folder. Added
`resolver.eval.final` with tests written first (`tests/eval/test_final.py`): it applies
`DEFAULT_POLICY` as is, and its source has no threshold search (a test checks). It writes
aggregates only, with a guard against line text, ids and codes, and refuses a second run
once `eval/final/test_run.json` (now gitignored) exists. `--dry-run` replays dev at $0;
it reproduced calibrate's numbers exactly. `--add-v1` adds the v1 baseline ($0).
`--publish` puts a headline block under the `docs/results.md` title, which
`run --publish` now keeps. `bootstrap_ci` is generic.
**Test was run once**: b5, 153 lines, 306 live calls, 0 cache hits, 0 fallbacks, **$0.087**
(total $0.572 of $4). Test vs dev (default run): ASSIGN 56.9% [49.0, 64.7] vs 50.3%;
precision 93.1% [87.4, 97.8] (6 of 87 wrong, exact lower bound 86.8%) vs 100% (0 of 78);
REVIEW 12.4% (19 lines, 8 fixable from the top 3); NO_MATCH F1 82.7% vs 86.5%; top-1/3/20
94.8 / 95.8 / 97.9% vs 95.8 / 95.8 / 99.0%; $0.569 / 1k lines (£0.46 at $1 = £0.80);
3.8 s/line; altered F1 83.3% (6 altered lines). v1: 88.2% coded at 52.6% precision (dev
83.2% at 51.2%). Ranking held on test; the 98% precision target was missed. No test line,
label or failure was read; only the totals in the record.
Tests: 248 passed, 3 xfailed; ruff and mypy clean.
Decided: the test result stands as published (no change after seeing test); £ at
$1 = £0.80.
Next: phase 6, part 1: the FastAPI service (`/v1/resolve`, `/v1/feedback`, `/healthz`).

## 2026-12-24 · Replan: test set becomes a reusable benchmark
Did: No code. The user challenged the wrap-up's "test is spent": measuring doesn't use up
a test set, and keeping it is what lets versions be compared. Impact check: supersedes
"Test is run once, at the end of phase 5". "Test labels are never read for anything but
counts" and "the test result stands as published" still hold. No finished work needs
rework now. `run --include-test` conflicts with the new rules (it re-fits a threshold and
writes test line text to `eval/runs/`) and is to be retired by the new benchmark-path item.
The next task (phase 6 part 1) is unchanged apart from one gotcha. Open questions 5 and 6
rewritten.
Decided: test is a reusable benchmark for frozen versions: frozen on dev first, never
used to choose between candidates, aggregates only, every use logged, and a change that a
test result prompted is also confirmed on a fresh held-out set.
Next: phase 6, part 1: the FastAPI service (unchanged).

## 2026-12-24 · Phase 6 part 1: the FastAPI service
Did: Added `resolver.serve`. `schemas.py` holds the request and response models (≤ 100 lines
per request, ≤ 1,000 characters per line). `service.py` has `Resolver`: one line goes
through `LLMJudgeMatcher` and `DEFAULT_POLICY` and comes back with a decision, code, top 3
for REVIEW, judge confidence, altered and fallback flags. `app.py` has `create_app()`, which
loads the catalogue and matcher once at startup (lifespan), and the routes
`GET /healthz`, `POST /v1/resolve` and `POST /v1/feedback`. Feedback is checked against the
catalogue and appended to `data/feedback/feedback.jsonl` (gitignored). Every response
carries the versions (package, catalogue version and sha256, model, extract and judge
prompts, τ values). Added FastAPI and uvicorn as main dependencies. Added
`LLMJudgeMatcher.forget()` so a long-running process doesn't keep every line it has seen.
Bug found by the tests: the SQLite response cache was bound to the thread that opened it,
and FastAPI runs sync endpoints on a thread pool, so every request failed. It now uses
`check_same_thread=False` and a lock, with a regression test. Tests in
`tests/serve/test_app.py`: real catalogue and retrieval, a scripted fake LLM. They cover
ASSIGN (high, medium), REVIEW (low pick; NONE on an exact code), NO_MATCH, the spent-budget
fallback, versions, the altered flag, memo cleanup, feedback written, a bad code giving 422,
and bad batches giving 422. Ran `uv run uvicorn resolver.serve.app:app --port 8765`, and
`/healthz` answered with the versions (catalogue sha `edff9bd2…`, judge_v4, run spend $0).
Spend: $0 (total still $0.572).
Tests: 262 passed, 3 xfailed; ruff and mypy clean.
Decided: lines the judge didn't answer are never ASSIGNed (REVIEW or NO_MATCH on retrieval);
the per-run LLM cap is per process (the user's choice).
Next: phase 6, part 2: a simple reviewer UI on the service.

## 2026-12-24 · Phase 6 part 2: reviewer page
Did: Added a reviewer page served by the FastAPI app (`GET /`, assets in
`src/resolver/serve/static/`: index.html, app.js, style.css; no build step). You paste lines
(≤ 100) and get a card per line: decision, code and title, judge confidence, altered and
fallback badges. REVIEW cards show the 3 candidates with Pick buttons, ASSIGN cards a
Confirm, and every card has "None fits" and an "other code" box. Choices post to
`/v1/feedback` with `decision_shown`, and a 422 shows on the card. The footer shows the
versions and this process's LLM spend. Invoice text is only put on the page with
`textContent`. Added `title` to each line result so ASSIGN shows the product name. Tests:
page and assets served with the right content types, the script calls the real endpoints and
shares the API's 100-line limit, and no HTML sinks (innerHTML etc.) in the script.
Browser check (Claude in Chrome), server run with `RESOLVER_LLM_BUDGET_PER_RUN_USD=0` so
every LLM call was refused ($0, rules-only):
- "PFOMEX24" → REVIEW with 3 candidates; Pick saved.
- "delivery charge" → NO_MATCH; an unknown code was refused with the error on the card.
- A line holding `<b>` and an `<img onerror>` showed as plain text; no console output.
- The feedback file held exactly the 2 saved records. It was deleted afterwards (test data).
Spend: $0 (total still $0.572).
Tests: 265 passed, 3 xfailed; ruff and mypy clean; `node --check` on app.js.
Decided: none.
Next: phase 6, part 3: batch backfill into DuckDB, with a cost estimate the user approves first.

## 2026-12-24 · Replan: the product goal is all products; the backfill covers every line
Did: No code. The user said the product must identify every product on an invoice, not
only doors; that was only in `docs/03_plan.md` as "ironmongery later". Counted the invoice
data ($0, counts only). It's in `legacy/classifier/data/raw/final_labeled.csv`, not `data/`:
7,587 lines (6,177 unique). By v1 category: Internal Door 1,906, Lock 1,898, Other 1,406,
Handle 1,127, Hinge 683, Fitting 381, Delivery 186. Share of revenue: Internal Door 47.5%,
Other 23.2%, Fitting 12.3%, Handle 8.3%, Lock 6.1%, Hinge 1.7%, Delivery 0.8%. Door
population (the gold sampler's filter): 2,288 lines, 2,006 unique, 1,508 not in gold, so
about $0.86 to resolve. The user remembered a manual category check; it's
`to_label_labeled.csv`, 1,412 lines (19%), the rule/model disagreements only. The user
found many external doors in "Internal Door" while labelling (there's no External Door
class). Impact check: no decision superseded, no finished work to redo. The next task's
scope changed. Status gains the family inventory and stage 2+. Phase 7 was explained to the
user; the order is unchanged.
Decided: the product goal is all products, with doors as stage 1. Non-door stages are
ordered by number of lines (the user: the product saves time chasing codes), so
ironmongery is likely next. `v1_category` is a weak label. The backfill writes every line
(family only for non-doors) and runs the LLM only on the 1,508 door texts (≤ $1.20), storing
the extraction's is_door/external as a second opinion. Open questions 7 (suppliers and
codes per family; the user will ask someone) and 8 (do charges need codes?).
Next: phase 6, part 3: the backfill (scope and cost approved).

## 2026-12-24 · Replan: delivery and fitting charges get no code
Did: No code. The user settled open question 8.
Decided: delivery and fitting lines only need identifying as a delivery charge or a fitting
charge, with no code and no catalogue. The family inventory checks that v1 "Fitting" is
really fitting charges.
Next: phase 6, part 3: the backfill, in a fresh session.

## 2026-12-24 · Phase 6 part 3: DuckDB backfill + analytics notebook
Did: `LLMExtractMatcher` keeps each text's extraction (cleared by `forget`), and `LineResult`
gains `is_door` / `external` (null on fallback; no prompt change). Added
`LLMClient.is_cached` and `extract_is_cached` (exact dry-run estimates), and
`load_lines` / `door_line_mask` in `resolver.gold.sample` (`load_population` unchanged).
Added `resolver.analytics.backfill`, which writes one DuckDB row per line to
`data/backfill.duckdb`. Door lines get the decision, code, attributes, flags and versions
from `Resolver.resolve`. Repeated texts are resolved once. It resumes: stored rows are
skipped and fallback rows re-tried. Added `resolver.analytics.families` (keyword groups) and
`notebooks/backfill_analytics.ipynb`. Added duckdb (main) and a `notebooks` group. Tests:
`tests/analytics/test_backfill.py` (scripted fake LLM: door/non-door rows, resume, fallback
then fill, gold marked and not resolved, keyword groups, notebooks have no outputs).
Dry run: 7,587 lines, 2,288 door lines, 2,006 unique, 1,508 not gold, as planned, but
1,725 texts uncached ($0.98), because ~190 unlabelled gold texts were never run. The user
chose to skip gold lines, which gave $0.87 for 1,524 texts. Run: Claude Code stopped it for
low memory after 486 texts ($0.280; stdout was buffered, so no log). It resumed with
`python -u` and finished 1,038 texts ($0.600). **Total $0.880, 0 fallbacks**; project total
$1.452 of $4. The notebook ran top to bottom (non-gold, 6,967 lines):
- Family inventory by lines: Lock 27.2%, Internal Door 20.0%, Other 18.6%, Handle 16.2%,
  Hinge 9.8%, Fitting 5.5%, Delivery 2.7%. Revenue: Internal Door 41.0%, Other 24.0%, Fitting
  14.7%. "Fitting" is 98.4% labour. Non-door-sized "Other": frames and linings 26%, fixings
  14%, plates 7%, seals 5%, architrave 5%, external doors 5%, unmatched 4%.
- Doors (1,668 lines): ASSIGN 58.9%, REVIEW 10.7%, NO_MATCH 30.4% (door-sized "Other" is 57%
  NO_MATCH). Assigned doors by quantity: oak 73.9%, white 20.0%, other 6.1%, steady across
  2021–24. Deanta 56.5%, LPD 40.0%, XL 3.6%. Ely 25.8% of assigned lines. 1981 x 762 is the
  top size (1,098 doors). 33 altered.
- Extraction vs v1: 77 external and 55 not a door; 40 and 31 of them filed as "Internal
  Door". Only 1 of these 132 assigned.
Tests: 286 passed, 3 xfailed; ruff, ruff format and mypy clean.
Decided: gold lines aren't sent to the LLM in the backfill (the user's call).
Next: phase 6, part 4: Docker image and compose demo.

## 2026-12-24 · Phase 6 part 4: Docker image and compose demo
Did: Added a multi-stage CPU `Dockerfile` (python:3.13-slim, uv 0.10.6, `uv sync --locked
--no-dev`, project installed editable from /app/src so the paths derived from source
location resolve under /app; non-root user; HEALTHCHECK on /healthz). `.dockerignore` is an
allowlist (pyproject, uv.lock, README, src/, the two catalogue files). `docker-compose.yml`:
port `127.0.0.1:${RESOLVER_PORT:-8000}`, LLM budget 0 by default, and the key passed through.
Added `scripts/docker_smoke.sh`: the image holds only the expected files, the cache and
feedback dirs are empty, it runs as non-root, /healthz answers with budget 0, and a synthetic
line resolves rules-only. Added a `docker` job to CI that builds the image and runs the
script. Added a README section. The user approved bind mounts (`.cache/llm`,
`data/feedback`) over named volumes, so the spend ledger and the $4 cap are shared with the
host.
Verified: image built, 1.02 GB (the venv is 622 MB; scipy, sklearn, onnxruntime and duckdb
are ~350 MB the service never imports). Smoke script passed locally. Port 8000 was held by
the user's other project, so `RESOLVER_PORT` was added and the demo ran on 8080. Page 200,
/healthz catalogue sha `edff9bd2…`, cap $0. Through the bind mount, 3 backfilled lines came
back from the shared SQLite cache (no fallback, same answers as the backfill). A synthetic
feedback record landed on the host and was deleted afterwards. Spend unchanged at $1.452.
GitHub Actions wasn't run (main is unpushed); CI runs the same build and script.
Tests: 286 passed, 3 xfailed; ruff, ruff format and mypy clean.
Decided: bind mounts, not named volumes (the user). CI runs a service smoke test, not the
eval: the gold set is private, so the eval gate stays local (noted in `docs/03_plan.md`).
Next: phase 7, part 1: the learning-loop design (training-data option for the user) and
the pairs builder.

## 2026-12-24 · Phase 7 part 1: learning-loop design + training pairs
Did: Wrote `docs/learning_loop.md` from measured numbers, and the user approved it. Dev lines
with the code in the top 1 / 5 / 10 (of 96): b3 no-dense 83 / 86 / 90, b3 + dense 74 / 87 / 92,
b4 86 / 91 / 94. So a better retriever can add about 2 lines to b5 at most; the room is in the
rules-only path and in a shorter judge shortlist. Added `resolver.learn.pairs` (weak labels +
feedback → anchor, positive, 3 hard negatives) and `resolver.learn.train` (CPU smoke run), a
`learn` dependency group (torch, sentence-transformers, psutil) and `tests/learn`.
Leak found while building: retrieval strips sizes before embedding, so a line that differs from
a gold line only by its size is the same model input. The near-copy filter let these through
(58 matching dev, 41 matching test). The tests then showed that `query_text` leaves "mm"
behind, which hid more of them. Both are now filtered with `size_free_key`.
Real data (counts): 813 weak lines, 725 unique texts, 505 after the gold filters, 438 after
the range cap (40), 405 distinct examples over 99 ranges, 1,215 negatives, 0 feedback. A separate
check found 0 gold wordings among the anchors and 0 negatives with a wrong size or range.
Smoke run (MiniLM, 299 triples, 20 steps): 0.64 min, peak 1.1 GB working set / 1.7 GB
committed, loss 0.67 → 0.11. The model was not scored on dev.
Spend: $0 (total still $1.452). No test labels read; test items were read for text and dates
only, to exclude them.
Tests: 294 passed, 3 xfailed; ruff, ruff format and mypy clean.
Decided: weak labels + feedback for training, dev only evaluates; bi-encoder first; the
three-condition promotion gate (all in PLAN.md).
Next: phase 7, part 2: fine-tune the bi-encoder and run the gate.

## 2026-12-24 · Phase 7 part 2: fine-tuned bi-encoder, rejected by the gate
Did: `resolver.learn.train` now does real training: a held-out slice split by wording (61 of 405
examples), a checkpoint per epoch with resume, and selection by MRR among all products of the right
size. Added `SentenceTransformerEmbedder` (its name holds a hash of the weights), an `embedder`
option on `LLMExtractMatcher`, and `resolver.learn.gate` (the three conditions, fixed/broken
counts, LLM budget 0, a stop if today's system doesn't reproduce its numbers, at most 4
configurations recorded in `docs/learning_gate.json`).
Trained 2 learning rates x 4 epochs, about 1.4 min per epoch, 1.2 GB peak. Best on the held-out
slice: 2e-5, epoch 1 (MRR 0.651 untuned -> 0.926); later epochs were no better.
Gate, 96 dev lines, 0 fallbacks: untuned MiniLM **reject** (rules-only top-1 83 -> 76, +2 -9);
fine-tuned **reject** (83 -> 82, +0 -1, p = 1.0; b4 top-5 91 -> 93 and top-10 94 -> 94 pass).
Fine-tuning undid most of the harm of untuned embeddings but fixed none of the 13 top-1 misses.
Checked resume on 48 rows: one epoch, then the same command with two continued from it.
Spend: $0 (total still $1.452). Test not touched.
Tests: 307 passed, 3 xfailed; ruff, ruff format and mypy clean.
Decided: nothing new; the approved gate was applied as written, and b3 without dense stays.
Next: diagnose the 13 top-1 misses, then the user picks harder negatives, a cross-encoder or stop.

## 2026-12-24 · Phase 7 part 3: top-1 misses diagnosed, learned fusion rejected by the gate
Did: Diagnosed the 13 dev lines rules-only top-1 misses: beaten by a different range 8, the same
range in another fire rating 2, another construction 1, another panel count 1, identical text 1.
The fine-tuned model alone ranks the right text first on 8 of them; rank fusion outvotes it on
all 8. Added `resolver.retrieve.fusion` (rank fusion moved there, plus `LinearFusion`: a learned
weight per signal), `resolver.learn.fusion` (fits it on weak labels, with similarities from 5
fold models so none are in-sample) and `--fusion` on the gate. The default ranking is unchanged:
the gate's incumbent check still gave 83 / 94 / 91.
Weak labels, cross-validated top-1: rank fusion 0.765, with the fine-tuned model 0.798, learned
0.827. Gate (configuration 3, run once): **reject**. Rules-only top-1 83 -> 87 (+5 -1, p = 0.109,
needs 0.05); b4 top-5 91 -> 94 and top-10 94 -> 94 pass. b4 top-1 86 -> 91 and rules-only top-5
86 -> 94 also rose, but they aren't gate conditions and aren't claimed.
Spend: $0 (total still $1.452). Test not touched.
Tests: 317 passed, 3 xfailed; ruff, ruff format and mypy clean.
Decided: configuration 3 is learned fusion (the user). The gate isn't changed after the result.
Next: the retrain -> gate -> promote script; the user may decide on more dev labels (question 10).

## 2026-12-24 · Phase 7 part 4: the retrain -> gate -> promote command
Did: Added `resolver.learn.promote`: pairs, train and fusion as separate processes, then the gate,
then "promoted" or "not promoted". On a pass it exports to ONNX, checks the vectors against torch
(limit 1e-5), scores the exported files on dev, and writes the manifest last. Added
`resolver.retrieve.promoted` (loads what the manifest names, refuses files whose hashes differ,
today's matcher with no manifest), `OnnxEmbedder` (no torch) and the eval system `b3_promoted`
(not in `--system all`). `gate.main` became `run_gate`; the conditions are unchanged, and a
promoted model becomes the incumbent. `train` and `fusion` give changed pairs their own folder
(they used to stop with an error). Added `onnxscript` to the `learn` group.
Real run on configuration 3: pairs rebuilt byte for byte, no epoch retrained, **not promoted**
(83 -> 87, +5 -1, p = 0.109; 94 -> 94; 91 -> 94), incumbent 83 / 94 / 91, gate record unchanged
(3 of 4 slots), nothing written to `data/learn/promoted/`. ONNX vs torch on the real fine-tuned
model: largest difference 1.6e-07 on synthetic text. The parity test caught an invalid export
(the output name clashed with one the exporter uses). The promote path has only run on synthetic
passes, because nothing has passed the gate.
Spend: $0 (total still $1.452). Test not touched.
Tests: 332 passed, 3 xfailed; ruff, ruff format and mypy clean.
Decided: a promotion doesn't reach the service until τ_review is re-chosen; an unrecorded model
needs `--new-configuration` (both approved by the user).
Next: phase 8, part 1: monitoring (or the 95 unlabelled dev items first, if the user prefers).

## 2026-12-25 · Phase 8 part 1: monitoring
Did: Added `resolver.serve.monitor`: one record per line the service resolves
(`data/monitoring/resolutions.jsonl`) and the metrics over records and feedback, at
`GET /v1/metrics?days=` and on a page at `GET /metrics`. `Resolver.resolve_traced` returns the
answer with its cost, LLM calls, cache hits and time; `resolve()` is unchanged for the backfill.
Feedback gained `code_shown`: the old records couldn't tell a confirmed ASSIGN from a changed one,
so there was no override rate to compute. Docker got a `data/monitoring` bind mount, and the smoke
script checks the folder is empty and that a resolved line shows up in the metrics.
Checked live with the server at budget 0: the empty page says "No lines resolved yet"; after 3
synthetic lines and 3 feedback records it showed 1 REVIEW, 2 NO_MATCH, 100% fallbacks and a 50%
override rate. That was headless Edge with the API called by curl (the Chrome extension wasn't
connected), so the period menu and the reviewer page's buttons weren't clicked. All test records
were deleted. The image was built and passed `scripts/docker_smoke.sh`.
Spend: $0 (total still $1.452). Test not touched.
Tests: 347 passed, 3 xfailed (run in three parts); ruff, ruff format and mypy clean.
Decided: records hold nothing a caller typed; how the override rate is defined (both in PLAN.md).
Next: phase 8, part 2: the simulated drift test (plan and cost to the user first).

## 2026-12-26 · Phase 8 part 2: simulated drift test
Did: Added `resolver.analytics.drift` (`--dry-run`, `--cap`), which writes `docs/drift_test.md`. The 8
Ely ranges (158 variants) are held out for 2022 H1 and added back; rates come from the monitoring
code, and the held-out lines are compared with their own full-catalogue answers. Four workers share
the cap ($0.05 each), so `BudgetGuard` now locks the ledger file across the process.
Result (236 non-gold lines): NO_MATCH 35.6% -> 63.1%, against 21-41% in normal quarters; ASSIGN 58.9%
-> 29.7%. Of 82 Ely lines, 66 went to NO_MATCH, 2 to REVIEW and **14 to another range's code** (12
Eton, 2 Eindhoven; 8 high and 6 medium confidence). 7 of the other 154 changed (4.5%, about judge
noise). The recovery is exact by construction (cached answers). On all 14 the extraction had read
"Ely" and reported it as not in the catalogue; on none of the other 56 assigned lines.
Spend: $0.080 of an approved $0.20 (total $1.533). A re-run with a $0 cap gave the same report. Test
not touched, no labels read, catalogue v1 unchanged.
Tests: 355 passed, 3 xfailed (run in three parts); ruff, ruff format and mypy clean.
Decided: none. Whether to use the missing-range flag is open question 11.
Next: phase 8, part 3: the write-up, after asking the user about question 11.

## 2026-12-26 · Replan: a missing-range check before the write-up
Did: No code. Measured the rule from cached answers ($0). The simple version (flagged as missing ->
REVIEW) blocked 2 correct dev codes and 24 of 983 backfill codes, mostly short or misspelt names of
ranges the catalogue has. Adding a resemblance test cut that to 0 and 2, and it still blocks all 14
wrong drift codes. Impact: extends the 15 Dec policy, thresholds unchanged; the service, drift
report and tests change; the published test result stays and describes the version without the rule.
Decided: build the narrower rule (the user approved it over the simple one).
Next: phase 8, part 3: the missing-range check, then the write-up.

## 2026-12-26 · Phase 8 part 3: the missing-range check
Did: Added `resolver.decide.missing_range` and applied it in `Resolver` after the policy decides: an
ASSIGN goes to REVIEW if the extraction names a range that isn't in the catalogue and the name
doesn't resemble the assigned range. Counts and variant words ("4L", "half light") don't count as a
resemblance. Results carry `missing_range`, the reviewer page shows a "range not in catalogue"
badge, and the versions have `policy` (`policy_v2`; records without it read as v1). The drift
report shows both versions.
Checked with the built service on cached answers: dev keeps all 78 / 80 / 78 correct codes over the 3
judge runs (the 1 wrong code in rerun2 stays, the check doesn't concern it); drift test 14 of 14 wrong
codes to REVIEW, 0 other lines; backfill 2 of 983 ASSIGNs change. The badge wasn't checked in a
browser.
Fixed a flaky test from part 1: it searched the records for "610", which can turn up in a latency.
Spend: $0 (total still $1.533). The test record, `docs/results.md` and `docs/calibration.md` are
unchanged.
Tests: 374 passed, 3 xfailed (run in three parts); ruff, ruff format and mypy clean.
Decided: none beyond the replan.
Next: phase 8, part 4: the write-up (outline to the user first).

## 2026-12-26 · Phase 8 part 4: the write-up
Did: Rewrote the README for an outside reader (examples, v1 against v2, targets, Mermaid diagram, what
didn't work, v1 to v2, limits). `docs/results.md` gained a hand-written block (targets, which policy
version each number describes, calibration / learning loop / drift in short) that `run`, `final` and
`ablations` keep when they republish, with a test. Fixed two labels in the headline: the v1 row is the
product matcher, not the classifier, and the lines are door lines from a stratified sample. The test
record is unchanged and test wasn't run.
Found: the README's three examples and 6 lines in `docs/01_current_state.md` were real invoice text;
all replaced with invented lines. 19 more committed files still match (listed in `docs/03_plan.md` §6).
Coverage and NO_MATCH F1 also missed their targets, which hadn't been said before.
The stored API key was rejected (401), so the README examples are labelled illustrative, not output.
Checked: a script compared the README and results numbers with their source files (0 mismatches) and
the examples with the invoice data (0 matches). The diagram was rendered in headless Edge.
Spend: $0 (total still $1.533).
Tests: 374 passed, 3 xfailed (run in three parts); ruff, ruff format and mypy clean.
Decided: none.
Next: the pre-publication checklist, starting with invoice text in committed files.

## 2026-12-26 · Pre-publication checklist, part 1: invoice text in the files
Did: The new API key works. Ran the README's four invented lines through `Resolver`: three answers were
as written, but the glazed Ely line gave NO_MATCH, not REVIEW. The README now shows real output, keeps
that line as a miss, and has a new REVIEW example (the fifth line tried).
Scanned the files: 27 matched, not 19; the other 8 are public supplier data. Reworded lines in 8 test
files, 2 docs and `testing.ipynb`, cleared the outputs of 6 v1 notebooks, and took the company's name out
of `01_current_state.md`. Added `tests/test_no_invoice_text.py` (1.6 s; skips without the private data),
and the no-outputs test now covers the v1 notebooks. The matches left are listed with reasons in
`docs/03_plan.md` §6.
Checked: a separate scanner found the same remaining matches. All 8 dev systems re-scored from the cache
(0 API calls) match `docs/results.md`. Test wasn't touched.
Not done: old commits still hold the lines and the company's name.
Spend: $0.0066 (total $1.539).
Tests: 377 passed, 3 xfailed (run in three parts); ruff, ruff format and mypy clean.
Decided: `extract_v2.md` stays as it is; the company isn't named (both the user).
Next: the git history: a fresh public repo or a rewrite, the user's choice.

## 2026-12-26 · Pre-publication checklist, part 2: the git history
Did: Rewrote the history in a separate copy with `git filter-repo`; this folder keeps the original.
In every commit: test lines reworded as in part 1, other real lines replaced by `[invoice line removed]`,
notebook outputs cleared, the company's name and 2 `.pyc` files removed, and the author's personal email
replaced by GitHub's no-reply address. Read the text cells of every notebook version: one was a pasted
AI-assistant answer (`attempt1.ipynb`), deleted here and in the copy.
Checked, on trial copies: a scan of every file version and commit message found no invoice lines beyond
the allowed ones, no company name and no personal email. Without the private data: 376 passed, 1 skipped,
3 xfailed; ruff and mypy clean. The reworded tests also pass at an October commit.
Limit: the scan finds whole lines of 4+ words, so shorter fragments could remain.
Spend: $0.
Decided (the user): rewrite rather than one clean commit; no-reply email; no pasted AI text.
Next: the user replaces the GitHub repo with the copy, then this folder moves onto the new history.

## 2026-12-26 · Published
Did: The user deleted the old GitHub repo, recreated it from the rewritten copy and made it public. This
folder's `main` now points at the new history; no files changed.
Checked: GitHub serves the commit that was tested, CI passed, and the old repo's last commit can't be
found there. The private backup of the original history is complete (`git bundle verify`).
Spend: $0.
Next: the user picks the next piece of work (precision, more dev labels, or stage 2).

## 2026-12-27 · Replan: a portfolio demo page before stage 2
Did: No code. The user wants a page for their portfolio site that introduces the product and shows it
working on example invoices, because visitors can't write door lines themselves.
Decided (the user): precision is accepted as written up; the demo replays recorded answers in a
self-contained `demo/` folder; its lines are invented but name real catalogue products. The README GIF
comes after the page, and stage 2 after that.
Next: build the demo page.

## 2026-12-27 · Demo page built (waiting for review)
Did: `demo/`: a static page with an intro, how-to, three invented invoices (23 lines) and the published
results. `scripts/record_demo.py` runs the lines through `Resolver` and saves the answers the page replays.
Right codes were written down before recording, except the Ely 5L/6L line, whose two codes were filled in
after the first recording because the lookup had used the wrong pattern.
Result: 12 ASSIGN, 2 REVIEW, 9 NO_MATCH; 1 miss (the glazed Ely line), marked on the page.
Checked: headless Edge at 1280, 800 and 375 px, keyboard only for the main flow: no errors, no sideways
scroll, no requests to other hosts. `tests/test_demo.py` checks the answers against the recording.
Spend: $0.011 (total $1.550).
Next: the user reviews the page.

## 2026-12-27 · Demo page approved, README GIF added
Did: The user approved the demo page. `scripts/demo_gif.py` films it into `docs/demo.gif`, now in the README.
Hard-coded colours moved to the settings at the top of `demo/style.css`, because the user may recolour the
page to match their portfolio site.
Fixed: "Start again" showed before anything had run (the button style overrode `hidden`). The first browser
check missed it; filming the page showed it.
Also fixed: `ResponseCache` could fail when several workers opened a brand-new cache at once ("duplicate
column name"). It showed up as one random failure in the drift tests. A new test forces the overlap.
Next: stage 2 (ironmongery), blocked on the suppliers and whether they publish codes.
