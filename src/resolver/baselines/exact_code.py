"""Baseline B0: exact supplier-code lookup.

Staff occasionally type the supplier's code into the description ("wfdowcg726").
When they do, it is close to certain. Otherwise this baseline abstains: high precision,
tiny coverage. It bounds the decision curve from one end.
"""

import re

import pandas as pd

from resolver.eval.types import Ranked


def _key(code: str) -> str:
    return re.sub(r"[^a-z0-9]", "", code.lower())


class ExactCodeMatcher:
    name = "b0_exact_code"

    def __init__(self, catalogue: pd.DataFrame) -> None:
        # Only real supplier codes: nobody types our generated keys on an invoice.
        supplier_codes = catalogue.loc[catalogue["code_source"] == "supplier", "code"]
        self._by_key = {_key(c): c for c in supplier_codes}

    def rank(self, text: str, k: int = 20) -> list[Ranked]:
        hits: list[Ranked] = []
        for token in re.findall(r"[a-z0-9-]{5,}", text.lower()):
            code = self._by_key.get(_key(token))
            if code and all(h.code != code for h in hits):
                hits.append(Ranked(code=code, score=100.0))
        return hits[:k]
