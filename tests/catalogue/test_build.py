"""Integration tests over the real (committed, public) supplier scrapes."""

import io

import pytest

from resolver.catalogue.build import CATALOGUE_PATH, build_products, to_frame
from resolver.catalogue.schema import CodeSource, Product
from resolver.catalogue.sources import RAW_DIR

pytestmark = pytest.mark.skipif(not RAW_DIR.exists(), reason="raw supplier scrapes not present")


@pytest.fixture(scope="module")
def products() -> list[Product]:
    built, _ = build_products()
    return built


def test_codes_are_unique(products: list[Product]) -> None:
    codes = [p.code for p in products]
    assert len(codes) == len(set(codes))


def test_every_supplier_is_present(products: list[Product]) -> None:
    by_supplier = {
        s: sum(p.supplier == s for p in products) for s in ("LPD", "Deanta", "XL Joinery")
    }
    assert by_supplier["LPD"] > 1500
    assert by_supplier["Deanta"] > 1000
    assert by_supplier["XL Joinery"] > 500


def test_known_lpd_product(products: list[Product]) -> None:
    (p,) = (p for p in products if p.code == "TEXMEX5P30")
    assert p.code_source == CodeSource.SUPPLIER
    assert (p.height_mm, p.width_mm, p.thickness_mm) == (1981, 762, 35)
    assert p.range_name == "Mexicano"
    assert p.colour == "white"
    assert p.official_description == "White Textured Mexicano 1981 x 762 x 35 mm"


def test_deanta_codes_are_generated(products: list[Product]) -> None:
    deanta = [p for p in products if p.supplier == "Deanta"]
    assert all(p.code_source == CodeSource.GENERATED and p.code.startswith("DEA-") for p in deanta)


def test_committed_catalogue_is_up_to_date(products: list[Product]) -> None:
    """Fails if the catalogue code changed but catalogue_v1.csv wasn't rebuilt.

    Fix: uv run python -m resolver.catalogue.build
    """
    buffer = io.StringIO()
    to_frame(products).to_csv(buffer, index=False, lineterminator="\n")
    committed = CATALOGUE_PATH.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert buffer.getvalue() == committed
