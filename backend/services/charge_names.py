"""How charge lines printed on a bill map to the engine's components."""

import re

# Normalized bill charge-line wording -> canonical component key.
# "Canonical key" is either "energy"/"fixed" (the engine's own fields) or
# the slug of a tax/adjustment's name in the tariff JSON (e.g. "gst").
CHARGE_NAME_ALIASES: dict[str, str] = {
    "cost of electricity": "energy",
    "energy charges": "energy",
    "energy charge": "energy",
    "units charges": "energy",
    "electricity charges": "energy",
    "fixed charges": "fixed",
    "fixed charge": "fixed",
    "meter rent": "fixed",
    "service rent": "fixed",
    "electricity duty": "electricity_duty",
    "e d": "electricity_duty",
    "gst": "gst",
    "general sales tax": "gst",
    "sales tax": "gst",
    "quarterly tariff adjustment": "qta",
    "qtr tariff adjustment": "qta",
    "qta": "qta",
    # K-Electric's own wording (E8), as printed on samples k-electric_001/002.
    # Section 3(1) of the Sales Tax Act 1990 is the standard-rate sales tax.
    "sales tax u s 3 1": "gst",
    "uniform quarterly adjustment": "qta",
    "variable peak": "energy",
    "variable off peak": "energy",
}

# K-Electric prints its energy line with the slab in the name, e.g.
# "Variable Upto 100 Units (Protected)". Anything mentioning a tax, duty,
# surcharge or adjustment is a different charge and stays unmatched.
_KE_VARIABLE_SLAB_RE = re.compile(
    r"^variable (?:up ?to|upto|from|above|first|next|\d)[a-z0-9 ]*\bunits?\b"
    r"(?: (?:lifeline|protected|un ?protected|non protected))?$"
)
_NOT_ENERGY_WORDS = {"tax", "gst", "duty", "surcharge", "adjustment", "fca", "fpa"}


def charge_component_key(name: str) -> str | None:
    """The engine component a printed charge line belongs to, or None.

    Exact wording only (plus K-Electric's slab-named energy line): "GST" and
    "GST on FPA" are different charges and must never share a key.
    """
    normalized = normalize_charge_name(name)
    if normalized in CHARGE_NAME_ALIASES:
        return CHARGE_NAME_ALIASES[normalized]
    if _KE_VARIABLE_SLAB_RE.match(normalized) and not _NOT_ENERGY_WORDS & set(normalized.split()):
        return "energy"
    return None


def is_surcharge(name: str) -> bool:
    """A levy added to the bill that GST applies to, e.g. "F.C surcharge".
    Late payment surcharge and tax-on-tax lines are not part of the supply.
    """
    # "L.P." normalises to two words, so rejoin it before checking.
    words = re.sub(r"\bl p\b", "lp", normalize_charge_name(name)).split()
    return "surcharge" in words and not {"late", "lp", "gst", "ed", "on"} & set(words)


def normalize_charge_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.strip().lower()).strip()
