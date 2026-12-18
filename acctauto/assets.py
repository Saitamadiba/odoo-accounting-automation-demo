"""Fixed assets: register, monthly depreciation under the reporting framework, register-to-ledger tie-out.

Odoo Community has no asset module, so the register is a file; the ledger side lives in Odoo.
"""
from __future__ import annotations

import csv
from datetime import date

from .audit import Audit
from .config import CLOSE_DATE, ENTITIES, PRIOR_END, REGISTER
from .frameworks import accumulated, params, ref
from .ledger import Ledger


def register() -> list[dict]:
    with open(REGISTER, newline="") as f:
        return [{**r, "cost": float(r["cost"])} for r in csv.DictReader(f)]


def acc_dep(a: dict, upto: date, p: dict | None = None) -> float:
    return accumulated(p or params("fixed_assets"), a["cost"], a["class"], date.fromisoformat(a["in_service"]), upto)


def depreciation(L: Ledger, audit: Audit, run_id: str) -> dict:
    from .monthend import _draft_entry_proposal
    res, reg = {}, register()
    for ent in ENTITIES:
        mine = [a for a in reg if a["entity"] == ent]
        rows = [{"id": a["id"], "name": a["name"], "cost": a["cost"], "charge": round(acc_dep(a, CLOSE_DATE) - acc_dep(a, PRIOR_END), 2),
                 "book_value": round(a["cost"] - acc_dep(a, CLOSE_DATE), 2)} for a in mine]
        charge = round(sum(r["charge"] for r in rows), 2)
        nk = f"dep:{ent}:2026-11"
        if charge:
            _draft_entry_proposal(L, audit, run_id, nk, ent, f"Depreciation {ent} Nov 2026: {charge:,.2f} on {len([r for r in rows if r['charge']])} assets",
                                  "Depreciation 2026-11", [{"account": L.acc(ent, "depreciation"), "debit": charge},
                                                           {"account": L.acc(ent, "accum"), "credit": charge}],
                                  f"{ref('fixed_assets')}: {params('fixed_assets')['method']}")
        prop = audit.proposal(nk)
        posted = bool(prop) and prop["status"] == "approved"
        ledger = sum(L.balance(ent, a, CLOSE_DATE.isoformat()) for a in {L.acc(ent, "fixed"), L.acc(ent, "accum")}) - (0 if posted else charge)
        book = round(sum(r["book_value"] for r in rows), 2)
        diff = round(ledger - book, 2)
        res[ent] = {"rows": rows, "charge": charge, "status": prop["status"] if prop else "nothing to book",
                    "ledger_book_value": round(ledger, 2), "register_book_value": book, "difference": diff}
        if abs(diff) >= 0.01:
            audit.exception(run_id, f"asset:{ent}", "asset_register_tieout", ent, "medium",
                            f"fixed assets in the ledger {ledger:,.2f} vs asset register {book:,.2f} ({diff:+,.2f} {ENTITIES[ent]['currency']})",
                            "an item was booked to fixed assets without a register entry (it is not being depreciated), or the reverse", diff,
                            ENTITIES[ent]["currency"], "asset_register.csv")
    audit.resolve_stale(run_id, "asset:")
    return res
