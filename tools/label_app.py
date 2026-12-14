"""Gold-set labelling UI.

    uv run --group tools streamlit run tools/label_app.py

Shows one invoice line at a time with candidate products (v1 matcher + fuzzy search),
plus a free search over the whole catalogue. Labels are appended to
eval/gold/labels.jsonl; re-labelling an item appends a newer record (last one wins).
"""

import json
from datetime import UTC, datetime

import pandas as pd
import streamlit as st

from resolver.catalogue.build import MANIFEST_PATH, load_catalogue
from resolver.gold.recheck import (
    AuditCatalogue,
    dropped_on_resave,
    label_history,
    recheck_reasons,
)
from resolver.gold.schema import (
    ITEMS_PATH,
    LABELS_PATH,
    Confidence,
    GoldItem,
    GoldLabel,
    NoMatchReason,
    append_jsonl,
    latest_labels,
    read_jsonl,
)
from resolver.gold.search import default_query, search, width_hint

st.set_page_config(page_title="Gold labelling", layout="wide")


@st.cache_data
def catalogue() -> pd.DataFrame:
    return load_catalogue().set_index("code", drop=False)


@st.cache_data
def items() -> list[GoldItem]:
    return list(read_jsonl(ITEMS_PATH, GoldItem))


@st.cache_resource
def audit_catalogue() -> AuditCatalogue:
    return AuditCatalogue(load_catalogue())


def catalogue_sha() -> str:
    return str(json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))["sha256"])


cat = catalogue()
audit_cat = audit_catalogue()
all_items = items()
labels = latest_labels(LABELS_PATH)
history = label_history(LABELS_PATH)

if not all_items:
    st.error(f"No items found. Run `uv run python -m resolver.gold.sample` first ({ITEMS_PATH}).")
    st.stop()

# ---------- navigation ----------
if "idx" not in st.session_state:
    unlabelled = [i for i, it in enumerate(all_items) if it.id not in labels]
    st.session_state.idx = unlabelled[0] if unlabelled else 0

with st.sidebar:
    done = sum(it.id in labels for it in all_items)
    st.progress(done / len(all_items), text=f"{done} / {len(all_items)} labelled")
    for split in ("dev", "test"):
        part = [it for it in all_items if it.split == split]
        st.caption(f"{split}: {sum(it.id in labels for it in part)} / {len(part)}")
    # "idx" is plain state, not a widget key, so buttons below can change it freely.
    goto = st.number_input(
        "Go to item #",
        0,
        len(all_items) - 1,
        value=st.session_state.idx,
        key=f"goto-{st.session_state.idx}",
    )
    if goto != st.session_state.idx:
        st.session_state.idx = int(goto)
        st.rerun()
    if st.button("Next unlabelled"):
        nxt = [i for i, it in enumerate(all_items) if it.id not in labels]
        if nxt:
            st.session_state.idx = nxt[0]
            st.rerun()

    # Re-check queue: labels written before a policy change that the new rules might
    # affect (v2: altered / external / missing size; v3: pairs and bi-folds), plus the
    # audit v1 checks for label errors (finish, catalogue hit, second supplier, fire).
    st.divider()
    st.markdown("**Policy / audit re-check**")
    for split in ("dev", "test"):
        queue = [
            i
            for i, it in enumerate(all_items)
            if it.split == split
            and it.id in labels
            and recheck_reasons(it, labels[it.id], audit_cat, history.get(it.id))
        ]
        if st.button(f"Next {split} re-check ({len(queue)} left)", disabled=not queue):
            later = [i for i in queue if i > st.session_state.idx]
            st.session_state.idx = (later or queue)[0]
            st.rerun()
    st.caption("Guidelines: eval/LABELLING_GUIDELINES.md")

item = all_items[st.session_state.idx]
existing = labels.get(item.id)

# ---------- the line ----------
st.subheader(f"Item {st.session_state.idx} · {item.split} · {item.invoice_date}")
st.code(item.description, language=None)
unit = (
    f"£{item.line_amount / item.quantity:.2f} each" if item.line_amount and item.quantity else "n/a"
)
st.caption(
    f"qty {item.quantity} · line £{item.line_amount} · {unit} · v1 category: {item.v1_category}"
    f" · appears {item.occurrences}x · v1 bucket: {item.v1_bucket}"
    + (" · **already labelled**" if existing else "")
)
if existing and (why := recheck_reasons(item, existing, audit_cat, history.get(item.id))):
    st.warning("Re-check: " + " · ".join(why) + ". Save again to clear it.")

selected: list[str] = []
alternatives: list[str] = []


def product_row(code: str, note: str, key_prefix: str) -> None:
    p = cat.loc[code]
    price = f" · £{p['price_gbp']:.2f}" if pd.notna(p["price_gbp"]) else ""
    c1, c2, c3 = st.columns([0.07, 0.07, 0.86])
    if c1.checkbox(
        "✔",
        key=f"{key_prefix}-sel-{item.id}-{code}",
        value=bool(existing and code in existing.codes),
        label_visibility="collapsed",
    ):
        selected.append(code)
    if c2.checkbox(
        "≈",
        key=f"{key_prefix}-alt-{item.id}-{code}",
        value=bool(existing and code in existing.alternatives),
        label_visibility="collapsed",
    ):
        alternatives.append(code)
    c3.markdown(
        f"**{p['official_description']}** — {p['supplier']} `{code}`"
        f" · {p['finish'] if pd.notna(p['finish']) else '?'} · {p['glazing']}"
        f" · FD{p['fire_rating']}{price} · _{note}_"
    )


st.markdown("##### Candidates  (✔ = the product · ≈ = equally plausible alternative)")
# The saved ✔ / ≈ codes are always shown: a code that's neither a candidate nor in the
# current search results would otherwise have no checkbox, and saving would drop it.
saved = [] if not existing else [*existing.codes, *existing.alternatives]
for code in saved:
    if code in cat.index:
        product_row(code, "saved label", "saved")
# Codes the label had before the audit that the first re-save dropped (possibly unseen).
for code in dropped_on_resave(history.get(item.id, [])):
    if code not in saved and code in cat.index:
        product_row(code, "before audit: dropped on re-save, restore?", "dropped")
        saved.append(code)
for cand in item.candidates:
    if cand.code not in saved:
        product_row(cand.code, f"{cand.source} {cand.score:.0f}", "cand")

st.markdown("##### Search the catalogue")
s1, s2, s3 = st.columns([0.6, 0.2, 0.2])
query = s1.text_input("Query", value=default_query(item.description), key=f"q-{item.id}")
suppliers = ["any", *sorted(cat["supplier"].unique())]
supplier = s2.selectbox("Supplier", suppliers, key=f"sup-{item.id}")
width = s3.number_input("Width mm (0 = any)", 0, 2500, 0, key=f"w-{item.id}")
pool = cat
if supplier != "any":
    pool = pool[pool["supplier"] == supplier]
if width:
    pool = pool[(pool["width_mm"] - width).abs() <= 10]
shown = {c.code for c in item.candidates} | set(saved)
# Ties go to the width filter if set, else to the width parsed from the line.
for code, score in search(query, pool, width or width_hint(item.description)):
    if code not in shown:
        product_row(code, f"search {score:.0f}", "search")

# ---------- decision ----------
st.markdown("##### Decision")
d1, d2 = st.columns(2)
reason_options = ["—", *[r.value for r in NoMatchReason]]
reason = d1.radio(
    "If NO product is ticked, why?",
    reason_options,
    horizontal=True,
    key=f"r-{item.id}",
    index=reason_options.index(existing.no_match_reason)
    if existing and existing.no_match_reason
    else 0,
)
confidence = d2.radio(
    "Confidence",
    [c.value for c in Confidence],
    horizontal=True,
    key=f"c-{item.id}",
    index=1 if existing and existing.confidence == Confidence.UNSURE else 0,
)
altered = st.checkbox(
    "Altered: the ticked stock door was cut down / re-sized / re-lipped",
    value=bool(existing and existing.altered),
    key=f"a-{item.id}",
)
notes = st.text_input("Notes", value=existing.notes if existing else "", key=f"n-{item.id}")

st.write(f"Selected: {selected or 'NO_MATCH'} · alternatives: {alternatives or '—'}")
b1, b2, b3 = st.columns(3)
if b1.button("Save & next", type="primary"):
    if not selected and reason == "—":
        st.error("Tick a product, or choose a NO_MATCH reason.")
    elif selected and reason != "—":
        st.error("A NO_MATCH reason only applies when no product is ticked.")
    elif altered and not selected:
        st.error("Altered needs the base door ticked. Made to measure is NO_MATCH bespoke_size.")
    else:
        append_jsonl(
            LABELS_PATH,
            GoldLabel(
                id=item.id,
                codes=selected,
                alternatives=[a for a in alternatives if a not in selected],
                no_match_reason=None if selected else NoMatchReason(reason),
                altered=altered,
                confidence=Confidence(confidence),
                notes=notes,
                catalogue_sha256=catalogue_sha(),
                labelled_at=datetime.now(UTC),
            ),
        )
        st.session_state.idx = min(st.session_state.idx + 1, len(all_items) - 1)
        st.rerun()
if b2.button("Previous"):
    st.session_state.idx = max(st.session_state.idx - 1, 0)
    st.rerun()
if b3.button("Skip"):
    st.session_state.idx = min(st.session_state.idx + 1, len(all_items) - 1)
    st.rerun()
