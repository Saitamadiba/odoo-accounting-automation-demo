"""Odoo ledger reads, drafts and the bank import. Nothing here can post.

Posting is done by the gate inside Odoo, for a signed-in approver (approve.py). Only the seed, signed in as
the administrator of an empty demo database, posts its synthetic history itself (SeedLedger in seed.py).
"""
from __future__ import annotations

from .config import ENTITIES
from .odoo import Odoo, OdooError


class Ledger:
    def __init__(self, o: Odoo):
        self.o = o
        self._company: dict[str, int] = {}
        self._acc: dict[tuple[int, str], int] = {}

    # ---- lookups -------------------------------------------------------------------------
    def company(self, key: str) -> int:
        if key not in self._company:
            rows = self.o.search_read("res.company", [["name", "=", ENTITIES[key]["name"]]], ["id"])
            if not rows:
                raise OdooError(f"company {ENTITIES[key]['name']} not found: run seed first")
            self._company[key] = rows[0]["id"]
        return self._company[key]

    def ctx(self, key: str) -> dict:
        return {"allowed_company_ids": [self.company(key)]}

    def acc(self, key: str, role_or_code: str) -> int:
        code = ENTITIES[key]["acc"].get(role_or_code, role_or_code)
        cid = self.company(key)
        if (cid, code) not in self._acc:
            rows = self.o.search_read("account.account", [["code", "=", code], ["company_ids", "in", [cid]]],
                                      ["id"], company=cid)
            if not rows:
                raise OdooError(f"{key}: account {code} not found")
            self._acc[(cid, code)] = rows[0]["id"]
        return self._acc[(cid, code)]

    def fx_accounts(self, key: str) -> tuple[int, int]:
        c = self.o.search_read("res.company", [["id", "=", self.company(key)]],
                               ["income_currency_exchange_account_id", "expense_currency_exchange_account_id"])[0]
        return c["income_currency_exchange_account_id"][0], c["expense_currency_exchange_account_id"][0]

    def journal(self, key: str, jtype: str) -> int:
        cid = self.company(key)
        rows = self.o.search_read("account.journal", [["company_id", "=", cid], ["type", "=", jtype]],
                                  ["id"], company=cid, order="id", limit=1)
        return rows[0]["id"]

    def currency(self, name: str) -> int:
        return currency_id(self.o, name)

    def suspense_account(self, key: str) -> int:
        c = self.o.search_read("res.company", [["id", "=", self.company(key)]],
                               ["account_journal_suspense_account_id"])[0]
        return c["account_journal_suspense_account_id"][0]

    # ---- writes ----------------------------------------------------------------------------
    def entry(self, key: str, date: str, ref: str, lines: list[dict], journal=None) -> int:
        """A draft journal entry. lines: {account, debit|credit, partner?, name?, currency?, amount_currency?}"""
        vals = {"move_type": "entry", "journal_id": journal or self.journal(key, "general"),
                "date": date, "ref": ref, "line_ids": []}
        for ln in lines:
            v = {"account_id": ln["account"], "name": ln.get("name", ref),
                 "debit": round(ln.get("debit", 0.0), 2), "credit": round(ln.get("credit", 0.0), 2)}
            if ln.get("partner"):
                v["partner_id"] = ln["partner"]
            if ln.get("currency"):
                v["currency_id"] = ln["currency"]
                v["amount_currency"] = round(ln["amount_currency"], 2)
            vals["line_ids"].append((0, 0, v))
        return self.o.create("account.move", vals, company=self.company(key))

    def seal(self, key: str, move_id: int) -> dict:
        """Odoo's fingerprint of a draft, its amount, and the role that amount needs."""
        return self.o.gate("seal", self.company(key), move_id)

    def import_bank_line(self, key: str, line_id: str, date: str, ref: str, amount: float, partner=None, account_number=None, partner_name=None) -> int:
        vals = {"date": date, "payment_ref": ref, "amount": round(amount, 2), "partner_id": partner, "account_number": account_number,
                "partner_name": partner_name}
        return self.o.gate("import_bank_line", self.company(key), line_id, {k: v for k, v in vals.items() if v is not None})

    def open_items(self, key: str, account_types=("asset_receivable", "liability_payable"), partner=None,
                   upto=None, fields=()) -> list[dict]:
        dom = [["company_id", "=", self.company(key)], ["parent_state", "=", "posted"],
               ["account_id.account_type", "in", list(account_types)], ["reconciled", "=", False],
               ["amount_residual", "!=", 0]]
        if partner:
            dom.append(["partner_id", "=", partner])
        if upto:
            dom.append(["date", "<=", upto])
        base = ["id", "move_id", "move_name", "partner_id", "account_id", "date", "date_maturity",
                "amount_residual", "amount_residual_currency", "currency_id", "ref", "name", "balance"]
        return self.o.search_read("account.move.line", dom, base + list(fields), company=self.company(key))

    def balance(self, key: str, account_id: int, upto: str, frm: str | None = None) -> float:
        dom = [["company_id", "=", self.company(key)], ["parent_state", "=", "posted"],
               ["account_id", "=", account_id], ["date", "<=", upto]]
        if frm:
            dom.append(["date", ">=", frm])
        rows = self.o.x("account.move.line", "read_group", dom, ["balance:sum"], [],
                        context=self.ctx(key))
        return round(rows[0]["balance"] or 0.0, 2) if rows else 0.0


_ccy_cache: dict[str, int] = {}


def currency_id(o: Odoo, name: str) -> int:
    if name not in _ccy_cache:
        _ccy_cache[name] = o.one("res.currency", [["name", "=", name], ["active", "in", [True, False]]])["id"]
    return _ccy_cache[name]
