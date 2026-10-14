"""Build the canonical catalogue from the raw supplier scrapes.

    uv run python -m resolver.catalogue.build

Writes catalogue/catalogue_v1.csv (one row per orderable door variant) and
catalogue/manifest.json (row counts, load report, content hash). Both are committed:
the inputs are public supplier pages, and the hash pins exactly which catalogue an
evaluation ran against.
"""

import hashlib
import json
from collections import Counter
from pathlib import Path

import pandas as pd

from resolver.catalogue.schema import Product
from resolver.catalogue.sources import LoadReport, load_deanta, load_lpd, load_xl_joinery

CATALOGUE_DIR = Path(__file__).resolve().parents[3] / "catalogue"
CATALOGUE_VERSION = "v1"
CATALOGUE_PATH = CATALOGUE_DIR / f"catalogue_{CATALOGUE_VERSION}.csv"
MANIFEST_PATH = CATALOGUE_DIR / "manifest.json"


def build_products() -> tuple[list[Product], list[LoadReport]]:
    products: list[Product] = []
    reports: list[LoadReport] = []
    for loader in (load_lpd, load_xl_joinery, load_deanta):
        loaded, report = loader()
        products.extend(loaded)
        reports.append(report)

    duplicates = [c for c, n in Counter(p.code for p in products).items() if n > 1]
    if duplicates:
        raise ValueError(f"Product codes are not unique across suppliers: {duplicates[:10]}")
    return sorted(products, key=lambda p: (p.supplier, p.code)), reports


def to_frame(products: list[Product]) -> pd.DataFrame:
    rows = [{**p.model_dump(), "official_description": p.official_description} for p in products]
    return pd.DataFrame(rows)


def load_catalogue(path: Path = CATALOGUE_PATH) -> pd.DataFrame:
    return pd.read_csv(path, dtype={"code": str}, keep_default_na=True)


def main() -> None:
    products, reports = build_products()
    CATALOGUE_DIR.mkdir(exist_ok=True)
    frame = to_frame(products)
    frame.to_csv(CATALOGUE_PATH, index=False, lineterminator="\n")

    content_hash = hashlib.sha256(CATALOGUE_PATH.read_bytes()).hexdigest()
    manifest = {
        "version": CATALOGUE_VERSION,
        "sha256": content_hash,
        # Codes only: unchanged by attribute fixes, so gold labels stay valid.
        "codes_sha256": hashlib.sha256("\n".join(sorted(frame["code"])).encode()).hexdigest(),
        "rows": len(frame),
        "by_supplier": frame["supplier"].value_counts().to_dict(),
        "by_code_source": frame.groupby(["supplier", "code_source"])
        .size()
        .unstack()
        .fillna(0)
        .astype(int)
        .to_dict(orient="index"),
        "load_reports": [
            {
                "supplier": str(r.supplier),
                "rows_in": r.rows_in,
                "loaded": r.loaded,
                "skipped": dict(r.skipped),
                "notes": dict(r.notes),
            }
            for r in reports
        ],
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
