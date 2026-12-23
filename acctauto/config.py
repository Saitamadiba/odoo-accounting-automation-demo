"""Demo constants: the period being closed, the group's entities, tolerances and the policy.

Everything here is synthetic. Account codes are those of Odoo's own charts: the US entity
uses Odoo's generic chart, the German entity the SKR03 chart Odoo installs for Germany.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
INBOX = DATA / "inbox"
MAIL = DATA / "mail"
VENDOR_STATEMENTS = DATA / "vendor_statements"
REGISTER = DATA / "asset_register.csv"
RULES = ROOT / "rules"
OUT = ROOT / "out"
AUDIT_DB = ROOT / "audit.db"
DEMO_USERS = ROOT / ".demo_users.json"
LIMITS = json.loads((ROOT / "odoo_addons/acctauto_guard/limits.json").read_text())   # the same file Odoo enforces
BOT_LOGIN = "acctauto-bot"

PERIOD_START = date(2026, 11, 1)
CLOSE_DATE = date(2026, 11, 30)
PRIOR_START = date(2026, 10, 1)
PRIOR_END = date(2026, 10, 31)
HISTORY_START = date(2026, 9, 1)

PREPARER = "acctauto"          # the bot's name in the audit trail; it can never approve

# USD value of one unit of each currency, by date (latest rate on or before a date applies).
USD_PER = {
    "EUR": [(date(2026, 7, 1), 1.1700), (date(2026, 9, 1), 1.1600), (date(2026, 10, 1), 1.1550), (date(2026, 10, 31), 1.1500),
            (date(2026, 11, 16), 1.1350), (date(2026, 11, 30), 1.1200)],
    "GBP": [(date(2026, 7, 1), 1.3500), (date(2026, 9, 1), 1.3400), (date(2026, 10, 1), 1.3350), (date(2026, 10, 31), 1.3300),
            (date(2026, 11, 16), 1.3200), (date(2026, 11, 30), 1.3100)],
}


def usd_per(ccy: str, on: date) -> float:
    if ccy == "USD":
        return 1.0
    rate = None
    for d, r in USD_PER[ccy]:
        if d <= on:
            rate = r
    if rate is None:
        raise ValueError(f"no {ccy} rate on {on}")
    return rate


def convert(amount: float, frm: str, to: str, on: date) -> float:
    return amount * usd_per(frm, on) / usd_per(to, on)


ENTITIES = {
    "INC": {
        "name": "Demo Group Inc.", "country": "US", "currency": "USD", "chart": "generic_coa",
        "acc": {"ar": "121000", "ap": "211000", "bank": "101401", "suspense": "101402",
                "revenue": "400000", "deferred": "212000", "fees": "620000", "capital": "301000",
                "clearing": "101450", "ic_payable": "211500", "ic_expense": "600100",
                "marketing": "962000", "software": "600000", "rent": "612000",
                "contractors": "600200", "fx_gain": "441000", "fx_loss": "641000",
                "fixed": "151000", "accum": "159000", "depreciation": "640100", "allowance": "121900",
                "bad_debt": "640200", "audit": "640300", "accrued": "211100", "card": "201100"},
        "new_accounts": [("101450", "Payment processor clearing", "asset_current", False),
                         ("211500", "Intercompany payable - Demo Group GmbH", "liability_payable", True),
                         ("600100", "Intercompany services", "expense", False),
                         ("600200", "Contractors", "expense", False),
                         ("159000", "Accumulated depreciation", "asset_fixed", False),
                         ("121900", "Allowance for doubtful accounts", "asset_current", False),
                         ("640100", "Depreciation", "expense_depreciation", False),
                         ("640200", "Credit loss expense", "expense", False),
                         ("640300", "Audit and closing costs", "expense", False)],
        "purchase_tax": None,
    },
    "GMBH": {
        "name": "Demo Group GmbH", "country": "DE", "currency": "EUR", "chart": "de_skr03",
        "acc": {"ar": "1410", "ap": "1610", "bank": "1201", "revenue": "8400", "ic_revenue": "8338",
                "eu_revenue": "8339", "ic_receivable": "1470", "fees": "4970", "capital": "0880",
                "office": "4930", "legal": "4950", "cleaning": "4250", "hosting": "4806",
                "consulting": "4900", "design": "4900", "rent": "4210",
                "fx_gain": None, "fx_loss": None,
                # SKR03 practice: depreciation is credited to the asset account itself (direct method)
                "fixed": "0410", "accum": "0410", "depreciation": "4830", "allowance": "0996",
                "bad_debt": "2450", "audit": "4957", "accrued": "0970"},
        "new_accounts": [("0880", "Share capital", "equity", False)],
        "purchase_tax": "19% I",
    },
}

# Controls. Amounts are in the entity's own currency.
TOL = {
    "po_price_pct": 2.0,        # unit price may exceed the PO price by at most 2 %
    "po_qty_over": 0.0,         # never bill more than received (3-way)
    "arith_abs": 0.02,          # rounding allowed between lines, net, VAT and gross
    "dup_window_days": 45,      # same vendor + amount within this window = possible duplicate
    "short_pay_abs": LIMITS["writeoff_max"],      # a receipt short by <= 25 (bank charges) may be written off, on approval
    "bank_date_days": 3,        # payout -> bank arrival window
    "flux_pct": 25.0, "flux_abs": {"USD": 5000.0, "EUR": 5000.0},
}

APPROVAL_LIMITS = [(float("inf") if limit is None else limit, role) for role, limit in LIMITS["roles"]]
ROLES = [role for _, role in APPROVAL_LIMITS]


def approver_role(amount: float) -> str:
    return next(role for limit, role in APPROVAL_LIMITS if abs(amount) <= limit)


POLICY_FILE = ROOT / "policy.json"
POLICY_FILES = [POLICY_FILE, RULES / "frameworks.json", RULES / "vat_rates.json"]


def load_policy() -> dict:
    return json.loads(POLICY_FILE.read_text())


def policy_sha256() -> str:
    """Fingerprint of the exact policy and rule files on disk: changing one character changes it."""
    return hashlib.sha256(json.dumps([[f.name, hashlib.sha256(f.read_bytes()).hexdigest()] for f in POLICY_FILES]).encode()).hexdigest()


def require_approved_policy(o) -> dict:
    """Refuse to run unless a signed-in controller approved exactly these files. The approval is kept in Odoo,
    where the bot can read it but not write it."""
    ok = o.gate("policy")
    if not ok or ok["sha256"] != policy_sha256():
        raise SystemExit("refusing to run: policy.json or rules/*.json " + (f"changed since {ok['by']} approved version {ok['version']}" if ok else
                         "were never approved") + ". A controller must run: acctauto policy --approve --login LOGIN")
    return ok
