"""Label audit v1 checks, on a tiny synthetic catalogue and synthetic lines."""

from datetime import UTC, datetime

import pandas as pd
import pytest

from resolver.gold.recheck import (
    FINISH_CONFLICT,
    NO_MATCH_HIT,
    SECOND_SUPPLIER,
    UNSTATED_FIRE,
    AuditCatalogue,
    audit_flags,
    dropped_on_resave,
    main,
    range_words,
    recheck_reasons,
)
from resolver.gold.schema import AUDIT_V1_DATE, GoldItem, GoldLabel, Split


def _p(code: str, supplier: str, title: str, range_name: str, **kw: object) -> dict[str, object]:
    base: dict[str, object] = {
        "code": code, "supplier": supplier, "title": title, "range_name": range_name,
        "material": None, "colour": None, "finish": None, "glazing": "solid",
        "glass_type": None, "door_type": "single", "fire_rating": 0,
        "height_mm": 1981, "width_mm": 762,
    }  # fmt: skip
    return base | kw


CATALOGUE = AuditCatalogue(
    pd.DataFrame(
        [
            _p(
                "A-OAK-PF",
                "LPD",
                "Oak Zorvan Prefinished",
                "Zorvan",
                material="oak",
                finish="prefinished",
            ),
            _p(
                "A-OAK-UF",
                "LPD",
                "Oak Zorvan Unfinished",
                "Zorvan",
                material="oak",
                finish="unfinished",
            ),
            _p(
                "B-OAK-PF",
                "Deanta",
                "Deanta Zorvan Prefinished Oak",
                "Zorvan",
                material="oak",
                finish="prefinished",
            ),
            _p(
                "B-GREY-PF",
                "Deanta",
                "Deanta Zorvan Prefinished Grey",
                "Zorvan",
                colour="grey",
                finish="prefinished",
            ),
            _p(
                "A-WHITE-FD30",
                "LPD",
                "White Quillon FD30",
                "Quillon",
                colour="white",
                finish="primed",
                fire_rating=30,
            ),
            _p("A-WHITE", "LPD", "White Quillon", "Quillon", colour="white", finish="primed"),
            _p(
                "A-KESTA-FD60",
                "LPD",
                "Oak Kesta 60 Minute",
                "Kesta",
                material="oak",
                fire_rating=60,
            ),
            _p(
                "A-ZORVAN-4L",
                "LPD",
                "Oak Zorvan Glazed 4L",
                "Zorvan 4L",
                material="oak",
                finish="prefinished",
                glazing="glazed",
                glass_type="clear",
            ),
        ]
    )
)
BEFORE = datetime(2026, 11, 27, tzinfo=UTC)


def _item(text: str) -> GoldItem:
    return GoldItem(
        id="i",
        split=Split.DEV,
        description=text,
        invoice_date=datetime(2023, 1, 1).date(),
        occurrences=1,
        v1_category="Internal Door",
        v1_bucket="ge90",
    )


def _label(**kw: object) -> GoldLabel:
    return GoldLabel.model_validate(
        {"id": "i", "catalogue_sha256": "s", "labelled_at": BEFORE, **kw}
    )


def _checks(text: str, **label_kw: object) -> set[str]:
    return {f.check for f in audit_flags(_item(text), _label(**label_kw), CATALOGUE)}


def test_range_words_drop_layout_codes_and_style_words() -> None:
    assert range_words("Mexicano Long Light") == {"mexicano"}
    assert range_words("Riviera 6L Rm2S") == {"riviera"}
    assert range_words("Shaker 4P") == frozenset()


# Each check: one synthetic line that should be flagged, and one that shouldn't.
@pytest.mark.parametrize(
    ("text", "label_kw", "check", "flagged"),
    [
        # Finish conflict
        ("zorvan prefinished oak 762 x 1981", {"codes": ["A-OAK-UF"]}, FINISH_CONFLICT, True),
        ("zorvan p/f oak 762 x 1981", {"codes": ["A-OAK-PF"]}, FINISH_CONFLICT, False),
        ("zorvan oak 762 x 1981", {"codes": ["A-OAK-UF"]}, FINISH_CONFLICT, False),
        # NO_MATCH, but the catalogue has the named range at this size
        ("zorvan oak 762 x 1981", {"no_match_reason": "not_in_catalogue"}, NO_MATCH_HIT, True),
        ("zorvan oak 30 x 78", {"no_match_reason": "too_vague"}, NO_MATCH_HIT, True),
        ("zorvan oak 686 x 1981", {"no_match_reason": "not_in_catalogue"}, NO_MATCH_HIT, False),
        # stated colour rules out every Zorvan at this size
        ("zorvan white 762 x 1981", {"no_match_reason": "not_in_catalogue"}, NO_MATCH_HIT, False),
        # stated fire rating: no FD30 Zorvan
        ("zorvan oak fd30 762 x 1981", {"no_match_reason": "too_vague"}, NO_MATCH_HIT, False),
        ("zorvan oak 762 x 1981", {"no_match_reason": "not_a_door"}, NO_MATCH_HIT, False),
        # Second supplier: LPD labelled, Deanta sells the same oak prefinished Zorvan
        ("zorvan prefinished 762 x 1981", {"codes": ["A-OAK-PF"]}, SECOND_SUPPLIER, True),
        (
            "zorvan prefinished 762 x 1981",
            {"codes": ["A-OAK-PF"], "alternatives": ["B-OAK-PF"]},
            SECOND_SUPPLIER,
            False,
        ),
        ("lpd zorvan prefinished 762 x 1981", {"codes": ["A-OAK-PF"]}, SECOND_SUPPLIER, False),
        ("zorvan unfinished 762 x 1981", {"codes": ["A-OAK-UF"]}, SECOND_SUPPLIER, False),
        # Unstated fire rating
        ("quillon white 762 x 1981", {"codes": ["A-WHITE-FD30"]}, UNSTATED_FIRE, True),
        ("quillon white fd30 762 x 1981", {"codes": ["A-WHITE-FD30"]}, UNSTATED_FIRE, False),
        ("quillon white fire door 762 x 1981", {"codes": ["A-WHITE-FD30"]}, UNSTATED_FIRE, False),
        # the named range only comes fire-rated at this size: the name implies it
        ("kesta oak 762 x 1981", {"codes": ["A-KESTA-FD60"]}, UNSTATED_FIRE, False),
    ],
)
def test_audit_check(text: str, label_kw: dict[str, object], check: str, flagged: bool) -> None:
    assert (check in _checks(text, **label_kw)) is flagged


def test_audit_flags_clear_once_saved_after_the_audit_date() -> None:
    item = _item("zorvan prefinished oak 762 x 1981")
    old = _label(codes=["A-OAK-UF"])
    assert any(r.startswith("audit:") for r in recheck_reasons(item, old, CATALOGUE))
    resaved = old.model_copy(update={"labelled_at": AUDIT_V1_DATE})
    assert not recheck_reasons(item, resaved, CATALOGUE)
    assert not any(r.startswith("audit:") for r in recheck_reasons(item, old))  # no catalogue


def test_cli_refuses_to_show_test_items() -> None:
    with pytest.raises(SystemExit):
        main(["--split", "test", "--show"])


def test_codes_dropped_on_the_first_resave_are_queued_until_saved_again() -> None:
    item = _item("zorvan prefinished oak 762 x 1981")
    old = _label(codes=["A-OAK-PF"], alternatives=["B-OAK-PF"])
    resave = old.model_copy(update={"alternatives": [], "labelled_at": AUDIT_V1_DATE})
    assert dropped_on_resave([old, resave]) == ["B-OAK-PF"]
    assert any("dropped B-OAK-PF" in r for r in recheck_reasons(item, resave, None, [old, resave]))
    confirmed = resave.model_copy()  # a second save after the audit confirms the drop
    assert not dropped_on_resave([old, resave, confirmed])
    assert not dropped_on_resave([old])  # not re-saved: nothing dropped
