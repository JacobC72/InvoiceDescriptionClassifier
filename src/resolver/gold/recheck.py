"""Re-check queue for labelling policy changes and the label audit.

Policy v2 (13 Dec 2026): a cut-down stock door gets its base code + altered=True;
external doors are not_a_door; a size the range isn't listed in is not_in_catalogue (sold
by the supplier) or too_vague (typo).
Policy v3 (13 Dec 2026, later): a pair / bi-fold line gets the supplier's set code if one
exists, otherwise the single door code (Deanta sells no sets).
Audit v1 (14 Dec 2026): rule-based checks for the label-error types found on dev (finish
conflict, NO_MATCH despite a catalogue hit, missing second-supplier ≈, unstated fire
rating). They use only the line, the label and the catalogue, never model predictions,
so fixing what they flag can't bias a model's score upwards.

Labels written before a change that could be affected by it are queued so the labeller
can revisit them in the app. For the test split the queue is worked through by the human
in the app: never print test items elsewhere. The CLI prints counts only for test.

    uv run python -m resolver.gold.recheck --split dev [--show]
"""

import argparse
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import pandas as pd

from resolver.catalogue.attributes import GLASS_TYPES
from resolver.gold.schema import (
    AUDIT_V1_DATE,
    ITEMS_PATH,
    LABELS_PATH,
    POLICY_V2_DATE,
    POLICY_V3_DATE,
    GoldItem,
    GoldLabel,
    NoMatchReason,
    Split,
    latest_labels,
    read_jsonl,
)
from resolver.normalise.dimensions import parse_sizes
from resolver.normalise.parse import EXTERNAL_WORDS, ParsedLine, normalise_text, parse_line
from resolver.retrieve.hybrid import SIZE_TOLERANCE_MM, SUPPLIER_WORDS

PAIR_WORDS = re.compile(r"\b(pairs?|bifolds?|french|double doors?)\b")

# Range-name words that describe a style or layout rather than naming the range, so a line
# containing them hasn't named the range ("shaker 4 panel" names no range).
GENERIC_RANGE_WORDS = {
    "panel", "light", "long", "half", "full", "offset", "arched", "square", "top", "pattern",
    "one", "three", "four", "quarter", "bevelled", "raised", "mouldings", "pairs", "pair",
    "single", "double", "flush", "ledged", "rustic", "industrial", "sidelight", "without",
    "lock", "block", "room", "divider", "dividers", "essential", "original", "statement",
    "minute", "style", "contemporary", "classical", "classique", "shaker", "victorian",
    "vertical", "horizontal", "line", "inlay", "knotty", "linear", "barn", "ladder", "cottage",
    "chocolate", "frame", "grain", "button", "bead", "colonist", "nostalgia", "wide",
}  # fmt: skip
FIRE_WORDING = re.compile(r"\bfd\d*\b|\bfire|\b(30|60) ?min")

# Short names used in reports and tests.
FINISH_CONFLICT = "finish conflict"
NO_MATCH_HIT = "NO_MATCH with a catalogue hit"
SECOND_SUPPLIER = "second supplier"
UNSTATED_FIRE = "unstated fire rating"
CHECKS = (FINISH_CONFLICT, NO_MATCH_HIT, SECOND_SUPPLIER, UNSTATED_FIRE)


def range_words(range_name: str) -> frozenset[str]:
    """The words of a range name that identify it ('Mexicano Long Light' -> {'mexicano'})."""
    words = range_name.lower().split()  # "4L", "W6", "Rm2S" are layout codes: dropped
    return frozenset(
        w for w in words if w.isalpha() and len(w) >= 3 and w not in GENERIC_RANGE_WORDS
    )


class AuditCatalogue:
    """Catalogue v1 in the shape the audit checks need."""

    def __init__(self, catalogue: pd.DataFrame) -> None:
        records = cast(list[dict[str, object]], catalogue.to_dict("records"))
        self.products = {str(r["code"]): r for r in records}
        self.range_words = {
            code: range_words(str(p["range_name"] or "")) for code, p in self.products.items()
        }
        self.vocabulary = tuple(
            sorted(
                {
                    w
                    for col in ("range_name", "title")
                    for v in catalogue[col].dropna()
                    for w in re.findall(r"[a-z]{4,}", str(v).lower())
                }
            )
        )
        self._parsed: dict[str, ParsedLine] = {}

    def parse(self, description: str) -> ParsedLine:
        if description not in self._parsed:
            self._parsed[description] = parse_line(description, self.vocabulary)
        return self._parsed[description]

    def named(self, line: ParsedLine) -> list[str]:
        """Codes of products whose range the line names (every identifying word present)."""
        words = set(re.findall(r"[a-z]+", line.text))
        return [code for code, rw in self.range_words.items() if rw and rw <= words]


def _same_size(p: dict[str, object], height: int | None, width: int) -> bool:
    if abs(int(p["width_mm"]) - width) > SIZE_TOLERANCE_MM:  # type: ignore[call-overload]
        return False
    return height is None or abs(int(p["height_mm"]) - height) <= SIZE_TOLERANCE_MM  # type: ignore[call-overload]


def _known(value: object) -> bool:
    return value is not None and not (isinstance(value, float) and pd.isna(value))


def _same_value(a: object, b: object) -> bool:
    return a == b if _known(a) and _known(b) else not _known(a) and not _known(b)


def _is_laminate(p: dict[str, object]) -> bool:
    return p["finish"] == "laminate" or "laminat" in str(p["title"]).lower()


def _stated_attributes_fit(
    p: dict[str, object], line: ParsedLine, laminate_must_be_stated: bool = True
) -> bool:
    """The product agrees with every attribute the line states.

    Unstated attributes don't count, except laminate (by default): like the judge prompt,
    a laminate door only fits a line that says laminate.
    """
    if line.finish and _known(p["finish"]) and p["finish"] != line.finish:
        return False
    if laminate_must_be_stated and _is_laminate(p) and line.finish != "laminate":
        return False
    if line.glazing and p["glazing"] != line.glazing:
        return False
    if line.fire_rating is not None and p["fire_rating"] != line.fire_rating:
        return False
    # A stated material must match; a coloured door with no material isn't "oak".
    if line.materials and p["material"] not in line.materials:
        return False
    if line.colours:
        # "light grey" fits "light ash grey"; an uncoloured (wood) door doesn't fit "white".
        colour = set(str(p["colour"]).split()) if _known(p["colour"]) else set()
        if not any(set(c.split()) <= colour for c in line.colours):
            return False
    glass = [g for g in GLASS_TYPES if re.search(rf"\b{g}\b", line.text)]
    if glass and _known(p["glass_type"]) and p["glass_type"] not in glass:
        return False
    # Panel / light counts: "5 panel" doesn't fit a 4L range, if both state one.
    line_counts = set(re.findall(r"\b\d[pl]\b", line.text))
    range_counts = set(re.findall(r"\b\d[pl]\b", str(p["range_name"]).lower()))
    return not (line_counts and range_counts and not line_counts & range_counts)


@dataclass(frozen=True)
class Flag:
    check: str
    reason: str


def audit_flags(item: GoldItem, label: GoldLabel, catalogue: AuditCatalogue) -> list[Flag]:
    """Audit v1 checks for one label, regardless of when it was saved."""
    line = catalogue.parse(item.description)
    products = catalogue.products
    labelled = [c for c in label.codes if c in products]
    flags: list[Flag] = []

    # 1. The line states a finish and a ✔ or ≈ code has a different one.
    if line.finish:
        for code in [*labelled, *(a for a in label.alternatives if a in products)]:
            finish = products[code]["finish"]
            if _known(finish) and finish != line.finish:
                flags.append(Flag(FINISH_CONFLICT, f"line says {line.finish}, {code} is {finish}"))
                break

    named = catalogue.named(line)
    size = line.sizes.size
    height, width = (size.height_mm, size.width_mm) if size else (None, line.sizes.width_only_mm)

    # 2. NO_MATCH, but the named range comes in the line's size. Trade convention: glazed,
    #    fire-rated and pair / bi-fold doors are called out, so a line saying none of those
    #    means a solid, non-fire single door.
    if (
        label.no_match_reason in (NoMatchReason.NOT_IN_CATALOGUE, NoMatchReason.TOO_VAGUE)
        and width is not None
    ):
        hits = [
            c
            for c in named
            if _same_size(products[c], height, width)
            and _stated_attributes_fit(products[c], line)
            and (line.glazing or products[c]["glazing"] == "solid")
            and (line.fire_rating is not None or not products[c]["fire_rating"])
            and (line.door_type or products[c]["door_type"] == "single")
        ]
        if hits:
            flags.append(
                Flag(
                    NO_MATCH_HIT,
                    f"{label.no_match_reason}, but the catalogue has {len(hits)} of the named "
                    f"range at this size, e.g. {hits[0]}",
                )
            )

    # 3. Another supplier sells the same door, the line names no supplier, and it isn't ≈.
    names_supplier = any(re.search(rf"\b{w}\b", line.text) for w in SUPPLIER_WORDS)
    if labelled and not names_supplier:
        listed = set(label.codes) | set(label.alternatives)
        for code in labelled:
            p = products[code]
            others = [
                c
                for c in named
                if c not in listed
                and (q := products[c])["supplier"] != p["supplier"]
                and _same_size(q, int(p["height_mm"]), int(p["width_mm"]))  # type: ignore[call-overload]
                and all(q[k] == p[k] for k in ("glazing", "door_type", "fire_rating"))
                # Laminate vs painted doesn't separate suppliers here: on dev the user
                # accepted LPD's laminate and Deanta's painted Montreal for the same line.
                and _stated_attributes_fit(q, line, laminate_must_be_stated=False)
                # Unstated colour / material: same as the labelled door (a grey variant of
                # an oak door would have been named).
                and (bool(line.colours) or _same_value(q["colour"], p["colour"]))
                and (bool(line.materials) or _same_value(q["material"], p["material"]))
            ]
            if others:
                flags.append(
                    Flag(
                        SECOND_SUPPLIER,
                        f"{products[others[0]]['supplier']} also sells it ({others[0]}): ≈?",
                    )
                )
                break

    # 4. A fire-rated code on a line with no fire wording, unless the named range at that
    #    size only comes fire-rated (then the range name implies it).
    if not FIRE_WORDING.search(line.text):
        for code in labelled:
            p = products[code]
            if not p["fire_rating"]:
                continue
            same = [
                c
                for c in named
                if _same_size(products[c], int(p["height_mm"]), int(p["width_mm"]))  # type: ignore[call-overload]
                and products[c]["glazing"] == p["glazing"]
            ]
            if any(not products[c]["fire_rating"] for c in same) or not same:
                flags.append(
                    Flag(UNSTATED_FIRE, f"{code} is FD{p['fire_rating']}, the line says no fire")
                )
                break
    return flags


def label_history(path: Path = LABELS_PATH) -> dict[str, list[GoldLabel]]:
    """Every saved version of each label, oldest first (labels.jsonl is append-only)."""
    history: dict[str, list[GoldLabel]] = {}
    for label in read_jsonl(path, GoldLabel):
        history.setdefault(label.id, []).append(label)
    return history


def dropped_on_resave(versions: list[GoldLabel]) -> list[str]:
    """✔ / ≈ codes the pre-audit label had that the first save after the audit dropped.

    The label app only drew checkboxes for candidates and search results, so a re-save
    could drop a saved code nobody saw. Saving again confirms the drop and clears this.
    """
    before = [v for v in versions if v.labelled_at < AUDIT_V1_DATE]
    after = [v for v in versions if v.labelled_at >= AUDIT_V1_DATE]
    if not before or len(after) != 1:
        return []
    kept = {*after[0].codes, *after[0].alternatives}
    return [c for c in [*before[-1].codes, *before[-1].alternatives] if c not in kept]


def audit_reasons(item: GoldItem, label: GoldLabel, catalogue: AuditCatalogue) -> list[str]:
    """Audit v1 reasons for a label saved before the audit (empty = leave it)."""
    if label.labelled_at >= AUDIT_V1_DATE:
        return []
    return [f"audit: {f.check}: {f.reason}" for f in audit_flags(item, label, catalogue)]


def recheck_reasons(
    item: GoldItem,
    label: GoldLabel,
    catalogue: AuditCatalogue | None = None,
    versions: list[GoldLabel] | None = None,
) -> list[str]:
    """Why this label might need changing under the newer policies (empty = leave it).

    With a catalogue, the audit v1 checks are included too; with the label's saved
    versions, so are codes a re-save dropped.
    """
    text = normalise_text(item.description)
    reasons = []
    if label.labelled_at < POLICY_V2_DATE:
        if parse_sizes(text).bespoke and not label.altered:
            reasons.append("alteration wording: base code + altered?")
        if EXTERNAL_WORDS.search(text) and label.no_match_reason != NoMatchReason.NOT_A_DOOR:
            reasons.append("external wording: not_a_door?")
        if label.no_match_reason == NoMatchReason.BESPOKE_SIZE:
            reasons.append("was bespoke_size: identifiable base door → code + altered?")
        if label.no_match_reason == NoMatchReason.NOT_IN_CATALOGUE:
            reasons.append("was not_in_catalogue: external → not_a_door; typo size → too_vague?")
    if label.labelled_at < POLICY_V3_DATE and PAIR_WORDS.search(text):
        reasons.append("pair/bifold: supplier's set code if it exists, else the single door")
    if catalogue is not None:
        reasons += audit_reasons(item, label, catalogue)
    if versions and (dropped := dropped_on_resave(versions)):
        reasons.append(f"re-save dropped {', '.join(dropped)}: restore it, or save to confirm")
    return reasons


def audit_counts(
    items: list[GoldItem], labels: dict[str, GoldLabel], catalogue: AuditCatalogue
) -> tuple[Counter[str], int]:
    """(flags per check, items with any flag) for labels saved before the audit."""
    per_check: Counter[str] = Counter()
    flagged = 0
    for it in items:
        label = labels.get(it.id)
        if label is None or label.labelled_at >= AUDIT_V1_DATE:
            continue
        flags = audit_flags(it, label, catalogue)
        per_check.update({f.check for f in flags})
        flagged += bool(flags)
    return per_check, flagged


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Label audit v1: flag counts per check.")
    parser.add_argument("--split", choices=[s.value for s in Split], required=True)
    parser.add_argument("--show", action="store_true", help="print flagged lines (dev only)")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # "≈" on a Windows console
    if args.show and args.split == Split.TEST:
        parser.error("--show is dev only: test items are reviewed in the label app, never printed")

    from resolver.catalogue.build import load_catalogue

    catalogue = AuditCatalogue(load_catalogue())
    all_items = list(read_jsonl(ITEMS_PATH, GoldItem))
    app_index = {it.id: i for i, it in enumerate(all_items)}  # the label app's item number
    items = [it for it in all_items if it.split == args.split]
    labels = latest_labels(LABELS_PATH)
    per_check, flagged = audit_counts(items, labels, catalogue)
    audited = sum(it.id in labels and labels[it.id].labelled_at < AUDIT_V1_DATE for it in items)
    print(f"{args.split}: {flagged} of {audited} labels flagged")
    for check in CHECKS:
        print(f"  {check}: {per_check[check]}")
    if args.show:
        for it in items:
            label = labels.get(it.id)
            if label is None or label.labelled_at >= AUDIT_V1_DATE:
                continue
            for f in audit_flags(it, label, catalogue):
                print(
                    f"\n#{app_index[it.id]} [{f.check}] codes {label.codes}"
                    f" ≈ {label.alternatives} {label.no_match_reason or ''}"
                    f"\n  {it.description!r}\n  {f.reason}"
                )


if __name__ == "__main__":
    main()
