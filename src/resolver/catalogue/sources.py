"""Load each supplier's raw scrape (legacy/product_matcher/data) into canonical Products."""

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from resolver.catalogue.attributes import (
    Size,
    attributes_from_title,
    finish_from_text,
    fire_rating_from_text,
    generated_code,
    parse_size,
)
from resolver.catalogue.schema import CodeSource, Product, Supplier

RAW_DIR = Path(__file__).resolve().parents[3] / "legacy" / "product_matcher" / "data"

CODE_PREFIX = {Supplier.LPD: "LPD", Supplier.DEANTA: "DEA", Supplier.XL_JOINERY: "XLJ"}


@dataclass
class LoadReport:
    supplier: Supplier
    rows_in: int = 0
    loaded: int = 0
    skipped: Counter[str] = field(default_factory=Counter)
    notes: Counter[str] = field(default_factory=Counter)


def _str(value: object) -> str | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    text = str(value).strip()
    return text or None


def _tidy_title(title: str) -> str:
    return re.sub(r"\s+", " ", title).strip()


def code_matches_size(code: str, size: Size) -> bool | None:
    """LPD and XL Joinery codes end in the width, in inches (…27) or mm (…726).

    Digits often run together with a pattern number ('OPFGOSUFP1027' = pattern 10, 27"),
    so check for the width as a substring rather than as a whole number.
    Returns None when the code carries no digits to check against.
    """
    digits = "".join(re.findall(r"\d+", code))
    if not digits:
        return None
    width_inches = round(size.width_mm / 25.4)
    return str(size.width_mm) in digits or str(width_inches) in digits


def _product(
    *,
    code: str,
    code_source: CodeSource,
    supplier: Supplier,
    title: str,
    size: Size,
    url: str,
    subcategory: str | None = None,
    finish_hint: str | None = None,
    fire_hint: str | None = None,
    price: float | None = None,
) -> Product:
    attrs = attributes_from_title(title, subcategory)
    finish = finish_from_text(finish_hint) if finish_hint else None
    return Product(
        code=code,
        code_source=code_source,
        supplier=supplier,
        title=title,
        range_name=attrs.range_name,
        material=attrs.material,
        colour=attrs.colour,
        finish=finish or attrs.finish,
        glazing=attrs.glazing,
        glass_type=attrs.glass_type,
        door_type=attrs.door_type,
        fire_rating=fire_rating_from_text(fire_hint) or attrs.fire_rating,
        height_mm=size.height_mm,
        width_mm=size.width_mm,
        thickness_mm=size.thickness_mm,
        price_gbp=price,
        source_url=url,
    )


def load_lpd(raw_dir: Path = RAW_DIR) -> tuple[list[Product], LoadReport]:
    """LPD: codes live only in the older scrape; categories only in the newer one.

    Both scrapes contain the same (URL, variant) pairs, so join on those.
    """
    report = LoadReport(Supplier.LPD)
    old = pd.read_csv(raw_dir / "lpd_products_raw_old.csv")
    new = pd.read_csv(raw_dir / "lpd_products_raw.csv")
    key = ["Source_URL", "Unnamed: 3"]
    crumbs = new[[*key, "Breadcrumb_Path"]].drop_duplicates(subset=key)
    df = old.merge(crumbs, on=key, how="left").drop_duplicates()
    report.rows_in = len(df)

    parts = df["Breadcrumb_Path"].fillna("").str.split("|")
    df["category"] = parts.str[2].str.strip()
    df["subcategory"] = parts.str[3].str.strip()
    df = df[df["category"] == "Internal Doors"]
    report.skipped["not an internal door"] = report.rows_in - len(df)

    candidates: list[tuple[Product, bool | None]] = []
    for record in df.to_dict("records"):
        title = _tidy_title(str(record["Parent_Product_Page"]))
        size = parse_size(_str(record["Unnamed: 3"]) or "")  # variant size string
        if size is None:
            report.skipped["no parseable size"] += 1
            continue
        code = _str(record["Code"])
        consistent = code_matches_size(code, size) if code else None
        if code is None or consistent is False:
            report.notes[
                "no supplier code -> generated"
                if code is None
                else "code/size mismatch -> generated"
            ] += 1
            code, source = (
                generated_code(CODE_PREFIX[Supplier.LPD], title, size),
                CodeSource.GENERATED,
            )
        else:
            source = CodeSource.SUPPLIER
        candidates.append(
            (
                _product(
                    code=code,
                    code_source=source,
                    supplier=Supplier.LPD,
                    title=title,
                    size=size,
                    url=str(record["Source_URL"]),
                    subcategory=_str(record["subcategory"]),
                    finish_hint=_str(record["Finish Type"]),
                    fire_hint=_str(record["Fire Rating"]),
                ),
                consistent,
            )
        )

    products = _dedupe_codes(candidates, report)
    report.loaded = len(products)
    return products, report


def load_xl_joinery(raw_dir: Path = RAW_DIR) -> tuple[list[Product], LoadReport]:
    report = LoadReport(Supplier.XL_JOINERY)
    df = pd.read_csv(raw_dir / "xljoinery_products_raw.csv").drop_duplicates()
    report.rows_in = len(df)
    candidates: list[tuple[Product, bool | None]] = []
    for record in df.to_dict("records"):
        title = _tidy_title(str(record["Product_Name"]))
        size = parse_size(str(record["Dimensions"]))
        if size is None:
            report.skipped["no parseable size"] += 1
            continue
        code = str(record["SKU"]).strip()
        # XL fire doors are marked by name / a "-FD" code suffix; they are FD30.
        fire_hint = "fd30" if "fire door" in title.lower() or code.endswith("-FD") else None
        candidates.append(
            (
                _product(
                    code=code,
                    code_source=CodeSource.SUPPLIER,
                    supplier=Supplier.XL_JOINERY,
                    title=title,
                    size=size,
                    url=str(record["Source_URL"]),
                    fire_hint=fire_hint,
                    price=float(record["Price"]) if pd.notna(record["Price"]) else None,
                ),
                code_matches_size(code, size),
            )
        )
    products = _dedupe_codes(candidates, report)
    report.loaded = len(products)
    return products, report


def load_deanta(raw_dir: Path = RAW_DIR) -> tuple[list[Product], LoadReport]:
    """Deanta publishes no product codes, so every key is generated from attributes."""
    report = LoadReport(Supplier.DEANTA)
    df = pd.read_csv(raw_dir / "deanta_products_raw.csv")
    report.rows_in = len(df)
    df = df[(df["Is_Variant_Row"] == True) & df["Source_URL"].str.contains("/internal-doors/")]  # noqa: E712
    report.skipped["not an internal door variant"] = report.rows_in - len(df)

    candidates: list[tuple[Product, bool | None]] = []
    for record in df.to_dict("records"):
        title = _tidy_title(str(record["Product_Title"]))
        size = parse_size(str(record["Variant_Value"]))
        if size is None:
            report.skipped["no parseable size"] += 1
            continue
        candidates.append(
            (
                _product(
                    code=generated_code(CODE_PREFIX[Supplier.DEANTA], title, size),
                    code_source=CodeSource.GENERATED,
                    supplier=Supplier.DEANTA,
                    title=title,
                    size=size,
                    url=str(record["Source_URL"]),
                    finish_hint=_str(record.get("Finish")),
                    fire_hint=_str(record.get("Fire Rate")),
                ),
                None,
            )
        )
    products = _dedupe_codes(candidates, report)
    report.loaded = len(products)
    return products, report


def _dedupe_codes(
    candidates: list[tuple[Product, bool | None]], report: LoadReport
) -> list[Product]:
    """Resolve duplicate codes.

    Identical products collapse to one. If one code is attached to *different* products
    (a known scraper misalignment), keep the variant whose size agrees with the code and
    give the others generated keys.
    """
    by_code: dict[str, list[tuple[Product, bool | None]]] = {}
    for product, consistent in candidates:
        by_code.setdefault(product.code, []).append((product, consistent))

    result: list[Product] = []
    for code, group in by_code.items():
        unique = list({p.model_dump_json(): (p, c) for p, c in group}.values())
        if len(group) > len(unique):
            report.notes["exact duplicate rows dropped"] += len(group) - len(unique)
        if len(unique) == 1:
            result.append(unique[0][0])
            continue
        unique.sort(key=lambda pc: pc[1] is not True)  # consistent variant first
        result.append(unique[0][0])
        for product, _ in unique[1:]:
            report.notes["duplicate code on different product -> generated"] += 1
            size = Size(product.height_mm, product.width_mm, product.thickness_mm)
            new_code = generated_code(CODE_PREFIX[Supplier(product.supplier)], product.title, size)
            if new_code == code:
                new_code += "-B"
            result.append(
                product.model_copy(update={"code": new_code, "code_source": CodeSource.GENERATED})
            )
    return result
