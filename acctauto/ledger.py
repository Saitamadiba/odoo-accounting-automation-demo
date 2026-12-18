"""Odoo ledger operations shared by the seed and by approved proposals.

Only two places call the posting helpers here: seed.py (building the synthetic history) and
audit.approve() (after a named human approved a proposal). The matching engines never do.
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
    def post(self, key: str, move_id: int):
        self.o.x("account.move", "action_post", [move_id], context=self.ctx(key))

    def entry(self, key: str, date: str, ref: str, lines: list[dict], post=False, journal=None) -> int:
        """A journal entry. lines: {account, debit|credit, partner?, name?, currency?, amount_currency?}"""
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
        mid = self.o.create("account.move", vals, company=self.company(key))
        if post:
            self.post(key, mid)
        return mid

    def statement_line(self, key: str, date: str, ref: str, amount: float, partner=None,
                       foreign=None, amount_currency=None, import_id=None, account_number=None, partner_name=None) -> int:
        vals = {"journal_id": self.journal(key, "bank"), "date": date, "payment_ref": ref,
                "amount": round(amount, 2)}
        if partner:
            vals["partner_id"] = partner
        if foreign:
            vals["foreign_currency_id"] = self.currency(foreign)
            vals["amount_currency"] = round(amount_currency, 2)
        if import_id:
            vals["ref"] = import_id            # the bank's own line id: imports are idempotent on it
        if account_number:
            vals["account_number"] = account_number
        if partner_name:
            vals["partner_name"] = partner_name
        return self.o.create("account.bank.statement.line", vals, company=self.company(key))

    def _suspense_line(self, key: str, st_id: int) -> dict:
        st = self.o.search_read("account.bank.statement.line", [["id", "=", st_id]], ["move_id"],
                                company=self.company(key))[0]
        susp = self.suspense_account(key)
        rows = self.o.search_read("account.move.line", [["move_id", "=", st["move_id"][0]],
                                                        ["account_id", "=", susp]],
                                  ["id", "balance"], company=self.company(key))
        if len(rows) != 1:
            raise OdooError(f"statement line {st_id}: expected one open suspense line, found {len(rows)}")
        return rows[0]

    def settle(self, key: str, st_id: int, account: int, partner=None, reconcile_with=(),
               writeoff=None) -> None:
        """Move a statement line's suspense side to `account` and reconcile it with open items.

        writeoff: (account_id, amount, label) for a small difference agreed by the approver,
        booked as a separate entry and reconciled with the same open items.
        """
        cid = self.company(key)
        line = self._suspense_line(key, st_id)
        vals = {"account_id": account}
        if partner:
            vals["partner_id"] = partner
        self.o.x("account.move.line", "write", [line["id"]], vals, context=self.ctx(key))
        if reconcile_with:
            self.o.x("account.move.line", "reconcile", [line["id"], *reconcile_with], context=self.ctx(key))
        if writeoff:
            wacc, amt, label = writeoff
            open_line = self.o.search_read("account.move.line", [["id", "in", list(reconcile_with)]],
                                           ["date", "amount_residual", "account_id"], company=cid)
            residual = sum(r["amount_residual"] for r in open_line)
            if abs(abs(residual) - abs(amt)) > 0.005:
                raise OdooError(f"write-off {amt} does not equal the residual {residual}: refused")
            dr_cr = ({"debit": abs(amt)}, {"credit": abs(amt)}) if residual > 0 else ({"credit": abs(amt)}, {"debit": abs(amt)})
            mid = self.entry(key, self._st_date(key, st_id), label, [
                {"account": wacc, **dr_cr[0], "name": label},
                {"account": account, "partner": partner, **dr_cr[1], "name": label}], post=True)
            wl = self.o.search_read("account.move.line", [["move_id", "=", mid], ["account_id", "=", account]],
                                    ["id"], company=cid)[0]["id"]
            still_open = [r for r in self.o.search_read("account.move.line", [["id", "in", list(reconcile_with)]],
                                                        ["id", "amount_residual"], company=cid)
                          if abs(r["amount_residual"]) > 0.005]
            self.o.x("account.move.line", "reconcile", [wl, *[r["id"] for r in still_open]], context=self.ctx(key))

    def _st_date(self, key, st_id) -> str:
        return self.o.search_read("account.bank.statement.line", [["id", "=", st_id]], ["date"],
                                  company=self.company(key))[0]["date"]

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
