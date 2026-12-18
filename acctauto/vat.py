"""VAT rates by country AND date (rules/vat_rates.json): an invoice is checked against the rates of its own date."""
from __future__ import annotations

import json
from datetime import date
from functools import lru_cache

from .config import RULES


@lru_cache
def table() -> dict:
    d = json.loads((RULES / "vat_rates.json").read_text())
    if not d.get("approved_by"):
        raise SystemExit("rules/vat_rates.json is not approved: refusing to run")
    return d["countries"]


def period(country: str, on: date) -> dict | None:
    for p in table().get(country, {}).get("periods", []):
        if (p["from"] or "0000") <= on.isoformat() <= (p["to"] or "9999"):
            return p
    return None


def allowed(entity_country: str, vendor_country: str, on: date) -> tuple[set[float], str]:
    """Rates a vendor invoice may show, and why. Raises KeyError when the table has no rates for that date."""
    if vendor_country != entity_country:
        return {0.0}, f"vendor in {vendor_country}: no local VAT on the invoice (reverse charge or import)"
    p = period(entity_country, on)
    if p is None:
        raise KeyError(f"no VAT rates for {entity_country} on {on}")
    return {float(x) for x in [p["standard"], *p["reduced"]]}, f"{entity_country} rates on {on}"
