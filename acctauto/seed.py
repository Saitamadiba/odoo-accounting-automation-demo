"""Build the synthetic group in a FRESH Odoo database, plus the November input files.

  * Odoo: two companies (Demo Group Inc., USD, generic chart; Demo Group GmbH, EUR, SKR03),
    rates, vendors, customers, intercompany partners, purchase orders, and the posted history of
    September and October (bills, invoices, payments, processor settlements, revenue releases).
  * data/: what arrives for the November close: e-mails with vendor invoices and statements (data/mail), the two bank
    statements, the payment processor's balance transactions and payouts, the subscription export.
  * data/planted.json: the answer key. Every planted problem, so tests can prove each one is
    caught and nothing clean is flagged.

Deterministic (seed 20261218). Refuses to run twice on the same database.
"""
from __future__ import annotations

import csv
import io
import json
import os
import random
import secrets
import shutil
from datetime import date, timedelta
from email.message import EmailMessage
from email.utils import formataddr

from .config import BOT_LOGIN, DATA, DEMO_USERS, ENTITIES, HISTORY_START, INBOX, MAIL, VENDOR_STATEMENTS, usd_per
from .ledger import Ledger, currency_id
from .odoo import Odoo, OdooError
from .pdfgen import write_invoice
from .revenue import Order, month_rollforward

SEED = 20261218
D = date.fromisoformat


def iban(country: str, bban: str) -> str:
    num = "".join(str(int(ch, 36)) for ch in (bban + country + "00"))
    return f"{country}{98 - int(num) % 97:02d}{bban}"


# ---------------------------------------------------------------------------------------------
# master data (all fictional)
# ---------------------------------------------------------------------------------------------
VENDORS = {
    # key: (entity, name, country, currency, vat id, bank, expense role, locale, address)
    "brandt": ("GMBH", "Brandt Cloud Hosting GmbH", "DE", "EUR", "DE811111111", iban("DE", "999999990000004411"), "hosting", "de", ["Hafenstraße 12", "20457 Hamburg"]),
    "kessler": ("GMBH", "Kessler Bürobedarf GmbH", "DE", "EUR", "DE822222222", iban("DE", "999999990000007720"), "office", "de", ["Lindenweg 3", "50667 Köln"]),
    "vogel": ("GMBH", "Vogel IT-Beratung GmbH", "DE", "EUR", "DE833333333", iban("DE", "999999990000001290"), "consulting", "de", ["Marktplatz 7", "80331 München"]),
    "hartmann": ("GMBH", "Hartmann Gebäudeservice GmbH", "DE", "EUR", "DE844444444", iban("DE", "999999990000003318"), "cleaning", "de", ["Ringstraße 40", "10115 Berlin"]),
    "lindner": ("GMBH", "Lindner Rechtsanwälte PartG mbB", "DE", "EUR", "DE855555555", iban("DE", "999999990000005561"), "legal", "de", ["Schlossallee 2", "60311 Frankfurt"]),
    "thames": ("GMBH", "Thames Design Studio Ltd", "GB", "GBP", "GB999999973", iban("GB", "ZZZZ00000012345678"), "design", "en", ["14 Riverside Walk", "London SE1 9XX"]),
    "bayview": ("INC", "Bayview Ad Network LLC", "US", "USD", "", "ACH 000000001-55210", "marketing", "en", ["410 Harbor Blvd", "San Diego, CA 92101"]),
    "crescent": ("INC", "Crescent Analytics Inc.", "US", "USD", "", "ACH 000000002-88017", "software", "en", ["22 Lake Shore Dr", "Chicago, IL 60601"]),
    "summit": ("INC", "Summit Workspace LLC", "US", "USD", "", "ACH 000000003-10442", "rent", "en", ["900 Market St", "San Francisco, CA 94102"]),
    "granite": ("INC", "Granite Contractor Services LLC", "US", "USD", "", "ACH 000000004-61370", "contractors", "en", ["75 Granite Way", "Austin, TX 78701"]),
}
CUSTOMERS = {
    # GmbH's B2B licence customers: (name, country, currency, sale tax, revenue role, bank)
    "alpen": ("Alpenblick Verlag GmbH", "AT", "EUR", "0% EU", "eu_revenue", iban("AT", "9999900000011223")),
    "rhein": ("Rheinwerk Media AG", "DE", "EUR", "19%", "revenue", iban("DE", "999999990000020001")),
    "utrecht": ("Utrecht Learning BV", "NL", "EUR", "0% EU", "eu_revenue", iban("NL", "ZZZZ0000123456")),
    "kaiser": ("Kaiser Fitness GmbH", "DE", "EUR", "19%", "revenue", iban("DE", "999999990000020002")),
    "elbe": ("Elbe Studios GmbH", "DE", "EUR", "19%", "revenue", iban("DE", "999999990000020003")),
    "donau": ("Donau Health GmbH", "DE", "EUR", "19%", "revenue", iban("DE", "999999990000020004")),
    "seeblick": ("Seeblick Apps GmbH", "DE", "EUR", "19%", "revenue", iban("DE", "999999990000020005")),
    "harbor": ("Harbor Kids Media Inc.", "US", "USD", "0% EX", "ic_revenue", "ACH 000000009-31337"),
}
CUSTOMERS |= {
    "nebel": ("Nebel Games GmbH", "DE", "EUR", "19%", "revenue", iban("DE", "999999990000020006")),
    "polar": ("Polar Verlag GmbH", "DE", "EUR", "19%", "revenue", iban("DE", "999999990000020007")),
}
MAIL_DOMAIN = {"brandt": "brandt-cloud.example", "kessler": "kessler-buero.example", "vogel": "vogel-it.example", "hartmann": "hartmann-service.example",
               "lindner": "lindner-recht.example", "thames": "thames-design.example", "bayview": "bayview-ads.example",
               "crescent": "crescent-analytics.example", "summit": "summit-workspace.example", "granite": "granite-contractors.example"}
ASSETS = [  # contributed by the shareholders on 2026-09-01: id, entity, name, class, cost
    ("A-001", "INC", "Laptops (10)", "it", 18990.0), ("A-002", "INC", "Meeting room furniture", "furniture", 6000.0),
    ("A-101", "GMBH", "Test devices and servers", "it", 14400.0), ("A-102", "GMBH", "Office furniture", "furniture", 7800.0),
    ("A-103", "GMBH", "Conference phone", "it", 850.0)]
USERS = [(BOT_LOGIN, "acctauto", "group_preparer"), ("ap.lead@demo-group.example", "Demo AP Lead", "group_ap_lead"),
         ("finance.manager@demo-group.example", "Demo Finance Manager", "group_finance_manager"),
         ("cfo@demo-group.example", "Demo CFO", "group_cfo"), ("controller@demo-group.example", "Demo Controller", "group_controller")]
IC_PARTNER = {"INC": "Demo Group GmbH (intercompany)", "GMBH": "Demo Group Inc. (intercompany)"}


class SeedLedger(Ledger):
    """Posts the synthetic history, as the administrator. The automation itself never uses this class."""

    def post(self, key: str, move_id: int):
        self.o.x("account.move", "action_post", [move_id], context=self.ctx(key))

    def entry(self, key, date, ref, lines, post=False, journal=None) -> int:
        mid = super().entry(key, date, ref, lines, journal)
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


class Seeder:
    def __init__(self):
        self.o = Odoo(user="admin", password=os.environ.get("ODOO_ADMIN_PASSWORD", "admin"))
        self.L = SeedLedger(self.o)
        self.rng = random.Random(SEED)
        self.partner: dict[str, int] = {}
        self.tax: dict[tuple[str, str], int] = {}
        self.planted: dict[str, list] = {"ap": [], "cash": [], "processor": [], "revenue": [], "ic": [], "fx": [], "flux": [],
                                         "mail": [], "statements": [], "receivables": [], "assets": [], "scans": [], "accruals": []}
        self.po: dict[str, dict] = {}

    # ---------------- setup ---------------------------------------------------------------
    def setup(self):
        o = self.o
        flag = o.search_read("ir.config_parameter", [["key", "=", "acctauto.seeded"]], ["value"])
        if flag:
            raise SystemExit("this database is already seeded: run scripts/reset_odoo.sh first")
        for grp in ("group_account_user", "group_account_manager"):
            gid = o.one("ir.model.data", [["module", "=", "account"], ["name", "=", grp]], ["res_id"])["res_id"]
            o.x("res.users", "write", [o.uid], {"groups_id": [(4, gid)]})
        for c in ("EUR", "GBP"):
            o.x("res.currency", "write", [currency_id(o, c)], {"active": True})
        inc = o.search_read("res.company", [["id", "=", 1]], ["id"])[0]["id"]
        o.x("res.company", "write", [inc], {"name": ENTITIES["INC"]["name"]})
        if not o.search_read("res.company", [["name", "=", ENTITIES["GMBH"]["name"]]], ["id"]):
            gid = o.create("res.company", {"name": ENTITIES["GMBH"]["name"], "currency_id": currency_id(o, "EUR"),
                                           "country_id": self.country("DE")})
            o.x("res.users", "write", [o.uid], {"company_ids": [(4, gid)]})
        allc = [r["id"] for r in o.search_read("res.company", [], ["id"])]
        o.x("res.users", "write", [o.uid], {"company_ids": [(6, 0, allc)], "company_id": inc})
        for key, ent in ENTITIES.items():
            cid = self.L.company(key)
            for code, name, atype, rec in ent["new_accounts"]:
                if not o.search_read("account.account", [["code", "=", code], ["company_ids", "in", [cid]]], ["id"], company=cid):
                    o.create("account.account", {"code": code, "name": name, "account_type": atype,
                                                 "reconcile": rec, "company_ids": [(6, 0, [cid])]}, company=cid)
        # rates: Odoo stores units of currency per one unit of the company currency
        for key in ENTITIES:
            cid, base = self.L.company(key), ENTITIES[key]["currency"]
            dates = sorted({d for lst in __import__("acctauto.config", fromlist=["USD_PER"]).USD_PER.values() for d, _ in lst})
            for ccy in ("USD", "EUR", "GBP"):
                if ccy == base:
                    continue
                for d in dates:
                    rate = usd_per(base, d) / usd_per(ccy, d)
                    o.create("res.currency.rate", {"currency_id": currency_id(o, ccy), "company_id": cid,
                                                   "name": d.isoformat(), "rate": round(rate, 6)})
        for key in ENTITIES:
            cid = self.L.company(key)
            for t in o.search_read("account.tax", [["company_id", "=", cid]], ["name", "type_tax_use"], company=cid):
                self.tax.setdefault((key, f"{t['type_tax_use']}:{t['name']}"), t["id"])

    def users(self):
        """The bot and four people, each with one role and a random password. In the demo the passwords share this laptop;
        in real use each person keeps their own, and the bot's machine holds only the bot's."""
        def group(name):
            return self.o.one("ir.model.data", [["module", "=", "acctauto_guard"], ["name", "=", name]], ["res_id"])["res_id"]
        companies, pw = [self.L.company(k) for k in ENTITIES], {}
        for login, name, grp in USERS:
            pw[login] = secrets.token_urlsafe(18)
            self.o.create("res.users", {"name": name, "login": login, "email": login if "@" in login else f"{login}@demo-group.example", "password": pw[login], "groups_id": [(6, 0, [group(grp)])],
                                        "company_ids": [(6, 0, companies)], "company_id": companies[0]})
        DEMO_USERS.unlink(missing_ok=True)
        with os.fdopen(os.open(DEMO_USERS, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            json.dump(pw, f, indent=1)

    def country(self, code):
        return self.o.one("res.country", [["code", "=", code]])["id"]

    def t(self, key, use, name):
        return self.tax[(key, f"{use}:{name}")]

    def partners(self):
        o, L = self.o, self.L
        for k, (ent, name, ctry, ccy, vat, bank, role, loc, addr) in VENDORS.items():
            cid = L.company(ent)
            pid = o.create("res.partner", {"name": name, "company_id": cid, "is_company": True,
                                           "country_id": self.country(ctry), "ref": vat or k.upper(), "email": f"billing@{MAIL_DOMAIN[k]}",
                                           "supplier_rank": 1}, company=cid)
            o.create("res.partner.bank", {"partner_id": pid, "acc_number": bank, "company_id": cid,
                                          "allow_out_payment": True}, company=cid)
            self.partner[k] = pid
        for k, (name, ctry, ccy, tax, role, bank) in CUSTOMERS.items():
            cid = L.company("GMBH")
            pid = o.create("res.partner", {"name": name, "company_id": cid, "is_company": True,
                                           "country_id": self.country(ctry), "customer_rank": 1,
                                           "email": f"accounts@{k}.example"}, company=cid)
            o.create("res.partner.bank", {"partner_id": pid, "acc_number": bank, "company_id": cid}, company=cid)
            self.partner[k] = pid
        # intercompany counterparties, each owned by the entity that books against it
        p_inc = o.create("res.partner", {"name": IC_PARTNER["INC"], "company_id": L.company("INC"), "is_company": True,
                                         "country_id": self.country("DE"), "ref": "IC-GMBH", "supplier_rank": 1}, company=L.company("INC"))
        o.x("res.partner", "write", [p_inc], {"property_account_payable_id": L.acc("INC", "ic_payable")}, context=L.ctx("INC"))
        p_gmbh = o.create("res.partner", {"name": IC_PARTNER["GMBH"], "company_id": L.company("GMBH"), "is_company": True,
                                          "country_id": self.country("US"), "ref": "IC-INC", "customer_rank": 1}, company=L.company("GMBH"))
        o.x("res.partner", "write", [p_gmbh], {"property_account_receivable_id": L.acc("GMBH", "ic_receivable")}, context=L.ctx("GMBH"))
        self.partner["ic_at_inc"], self.partner["ic_at_gmbh"] = p_inc, p_gmbh

    # ---------------- purchase orders ------------------------------------------------------
    def product(self, ent, name, role):
        cid = self.L.company(ent)
        pid = self.o.create("product.product", {"name": name, "type": "service", "company_id": cid,
                                                "purchase_method": "receive", "supplier_taxes_id": [(6, 0, [])],
                                                "taxes_id": [(6, 0, [])]}, company=cid)
        tmpl = self.o.search_read("product.product", [["id", "=", pid]], ["product_tmpl_id"], company=cid)[0]["product_tmpl_id"][0]
        self.o.x("product.template", "write", [tmpl], {"property_account_expense_id": self.L.acc(ent, role)}, context=self.L.ctx(ent))
        return pid

    def make_po(self, number, vendor, odate, lines, received=None):
        ent, _, _, ccy = VENDORS[vendor][:4]
        role = VENDORS[vendor][6]
        cid = self.L.company(ent)
        tax = [(6, 0, [self.t(ent, "purchase", ENTITIES[ent]["purchase_tax"])])] if ENTITIES[ent]["purchase_tax"] and VENDORS[vendor][2] == "DE" else [(6, 0, [])]
        ol = []
        for desc, qty, price in lines:
            ol.append((0, 0, {"product_id": self.product(ent, desc, role), "name": desc, "product_qty": qty,
                              "price_unit": price, "taxes_id": tax, "date_planned": odate}))
        po = self.o.create("purchase.order", {"name": number, "partner_id": self.partner[vendor], "company_id": cid,
                                              "currency_id": currency_id(self.o, ccy), "date_order": odate,
                                              "order_line": ol}, company=cid)
        self.o.x("purchase.order", "button_confirm", [po], context=self.L.ctx(ent))
        pl = self.o.search_read("purchase.order.line", [["order_id", "=", po]], ["id", "product_qty"], company=cid, order="id")
        for i, row in enumerate(pl):
            q = row["product_qty"] if received is None else received[i]
            self.o.x("purchase.order.line", "write", [row["id"]], {"qty_received": q}, context=self.L.ctx(ent))
        self.po[number] = {"id": po, "vendor": vendor, "lines": [r["id"] for r in pl], "spec": lines}
        return po

    # ---------------- posted history --------------------------------------------------------
    def bill(self, vendor, ref, d, lines, post=True, po=None):
        ent, _, ctry, ccy = VENDORS[vendor][:4]
        role = VENDORS[vendor][6]
        tax_ids = [(6, 0, [self.t(ent, "purchase", "19% I")])] if ctry == "DE" else [(6, 0, [])]
        il = []
        for i, (desc, qty, price) in enumerate(lines):
            v = {"name": desc, "quantity": qty, "price_unit": price, "account_id": self.L.acc(ent, role), "tax_ids": tax_ids}
            if po:
                v["purchase_line_id"] = self.po[po]["lines"][i]
            il.append((0, 0, v))
        mid = self.o.create("account.move", {"move_type": "in_invoice", "partner_id": self.partner[vendor], "ref": ref,
                                             "invoice_date": d, "date": d, "currency_id": currency_id(self.o, ccy),
                                             "invoice_date_due": (D(d) + timedelta(days=30)).isoformat(),
                                             "invoice_line_ids": il}, company=self.L.company(ent))
        if post:
            self.L.post(ent, mid)
        return mid

    def out_invoice(self, ent, partner_key, d, lines, ccy, tax_name, role):
        tax_ids = [(6, 0, [self.t(ent, "sale", tax_name)])] if tax_name else [(6, 0, [])]
        il = [(0, 0, {"name": desc, "quantity": q, "price_unit": p, "account_id": self.L.acc(ent, role),
                      "tax_ids": tax_ids}) for desc, q, p in lines]
        mid = self.o.create("account.move", {"move_type": "out_invoice", "partner_id": self.partner[partner_key],
                                             "invoice_date": d, "date": d, "invoice_date_due": (D(d) + timedelta(days=21)).isoformat(),
                                             "currency_id": currency_id(self.o, ccy), "invoice_line_ids": il},
                            company=self.L.company(ent))
        self.L.post(ent, mid)
        return self.o.search_read("account.move", [["id", "=", mid]], ["id", "name", "amount_total", "amount_residual"],
                                  company=self.L.company(ent))[0]

    def move_ar_ap_line(self, ent, move_id):
        return self.o.search_read("account.move.line", [["move_id", "=", move_id],
                                                        ["account_id.account_type", "in", ["asset_receivable", "liability_payable"]]],
                                  ["id", "amount_residual", "account_id", "partner_id"], company=self.L.company(ent))[0]

    def pay_via_statement(self, ent, move_id, d, label, amount, foreign=None, amount_currency=None):
        line = self.move_ar_ap_line(ent, move_id)
        st = self.L.statement_line(ent, d, label, amount, partner=line["partner_id"][0], foreign=foreign,
                                   amount_currency=amount_currency)
        self.L.settle(ent, st, line["account_id"][0], partner=line["partner_id"][0], reconcile_with=[line["id"]])

    def history(self):
        L, rng = self.L, self.rng
        # opening capital
        st = L.statement_line("INC", "2026-09-01", "Capital contribution", 1_500_000)
        L.settle("INC", st, L.acc("INC", "capital"))
        st = L.statement_line("GMBH", "2026-09-01", "Stammkapital Einzahlung", 400_000)
        L.settle("GMBH", st, L.acc("GMBH", "capital"))

        # --- GmbH October bills -----------------------------------------------------------
        oct_bills = {}
        oct_bills["brandt"] = self.bill("brandt", "BCH-2026-1008", "2026-10-02", [("Cloud hosting October", 1, 3180.00)])
        oct_bills["hartmann"] = self.bill("hartmann", "HG-26-10-118", "2026-10-03", [("Büroreinigung Oktober", 1, 940.00)])
        oct_bills["lindner"] = self.bill("lindner", "LR-2026-0331", "2026-10-09", [("Vertragsprüfung", 4, 450.00)])
        self.make_po("PO-GMBH-0007", "kessler", "2026-10-06", [("Druckerpapier A4 (Karton)", 20, 24.90), ("Toner schwarz", 6, 89.00)])
        oct_bills["kessler"] = self.bill("kessler", "KB-2026-0412", "2026-10-14",
                                         [("Druckerpapier A4 (Karton)", 20, 24.90), ("Toner schwarz", 6, 89.00)], po="PO-GMBH-0007")
        self.make_po("PO-GMBH-0008", "vogel", "2026-10-01", [("IT-Beratung Tagessatz", 12, 950.00)])
        oct_bills["vogel"] = self.bill("vogel", "VIT-26-0587", "2026-10-31", [("IT-Beratung Tagessatz", 12, 950.00)], po="PO-GMBH-0008")
        self.make_po("PO-GMBH-0009", "thames", "2026-10-02", [("App store artwork set", 1, 4800.00)])
        oct_bills["thames"] = self.bill("thames", "TDS-1187", "2026-10-20", [("App store artwork set", 1, 4800.00)], po="PO-GMBH-0009")
        # paid in October: lindner, kessler
        for k, d in (("lindner", "2026-10-23"), ("kessler", "2026-10-28")):
            amt = self.move_ar_ap_line("GMBH", oct_bills[k])["amount_residual"]
            self.pay_via_statement("GMBH", oct_bills[k], d, f"Überweisung {VENDORS[k][1]}", amt)
        self.oct_bills_gmbh = oct_bills

        # --- Inc October bills --------------------------------------------------------------
        inc = {}
        inc["bayview1"] = self.bill("bayview", "BAN-55102", "2026-10-07", [("Paid social campaign wk 40-41", 1, 6200.00)])
        inc["bayview2"] = self.bill("bayview", "BAN-55188", "2026-10-21", [("Paid social campaign wk 42-43", 1, 5900.00)])
        inc["summit"] = self.bill("summit", "SW-10-2026", "2026-10-01", [("Office rent October", 1, 8500.00)])
        self.make_po("PO-INC-0004", "crescent", "2026-09-28", [("Analytics platform - monthly", 1, 3200.00)])
        inc["crescent"] = self.bill("crescent", "CA-77120", "2026-10-01", [("Analytics platform - monthly", 1, 3200.00)], po="PO-INC-0004")
        self.make_po("PO-INC-0005", "granite", "2026-10-01", [("Contract QA engineer (hours)", 150, 85.00)])
        inc["granite"] = self.bill("granite", "GCS-3391", "2026-10-31", [("Contract QA engineer (hours)", 150, 85.00)], po="PO-INC-0005")
        self.pay_via_statement("INC", inc["summit"], "2026-10-02", "ACH SUMMIT WORKSPACE RENT OCT", -8500.00)
        self.pay_via_statement("INC", inc["crescent"], "2026-10-15", "ACH CRESCENT ANALYTICS", -3200.00)
        self.oct_bills_inc = inc

        # --- GmbH customer invoices (Oct + Nov) -------------------------------------------
        self.cust_inv = []
        plan = [("alpen", "2026-10-05", 4200.0), ("rhein", "2026-10-06", 2800.0), ("utrecht", "2026-10-08", 5600.0),
                ("kaiser", "2026-10-12", 1950.0), ("elbe", "2026-10-14", 3300.0), ("donau", "2026-10-16", 2450.0),
                ("seeblick", "2026-10-19", 1200.0), ("rhein", "2026-10-26", 2800.0), ("alpen", "2026-11-02", 4200.0),
                ("kaiser", "2026-11-03", 1950.0), ("kaiser", "2026-11-03", 1950.0), ("utrecht", "2026-11-04", 5600.0),
                ("elbe", "2026-11-05", 3300.0), ("donau", "2026-11-06", 3900.0), ("seeblick", "2026-11-09", 1200.0),
                ("rhein", "2026-11-10", 2800.0), ("alpen", "2026-11-12", 2100.0), ("elbe", "2026-11-16", 1650.0),
                ("donau", "2026-11-18", 2450.0), ("utrecht", "2026-11-20", 2800.0)]
        for cust, d, net in plan:
            name, ctry, ccy, tax, role, _ = CUSTOMERS[cust]
            inv = self.out_invoice("GMBH", cust, d, [("App licence and support", 1, net)], ccy, tax, role)
            inv["cust"] = cust
            self.cust_inv.append(inv)
        self.harbor = self.out_invoice("GMBH", "harbor", "2026-10-12", [("White-label app licence", 1, 12000.0)], "USD", "0% EX", "ic_revenue")
        # two October invoices were paid in October
        for inv, d in ((self.cust_inv[1], "2026-10-27"), (self.cust_inv[3], "2026-10-30")):
            line = self.move_ar_ap_line("GMBH", inv["id"])
            st = L.statement_line("GMBH", d, f"{CUSTOMERS[inv['cust']][0]} {inv['name']}", inv["amount_total"], partner=line["partner_id"][0])
            L.settle("GMBH", st, line["account_id"][0], partner=line["partner_id"][0], reconcile_with=[line["id"]])

        # two late payers: one reminder case, one that needs a decision
        self.polar = self.out_invoice("GMBH", "polar", "2026-09-10", [("App licence and support", 1, 1500.0)], "EUR", "19%", "revenue")
        self.nebel = self.out_invoice("GMBH", "nebel", "2026-07-15", [("App licence and support", 1, 3000.0)], "EUR", "19%", "revenue")
        self.planted["receivables"] += [
            {"kind": "collections", "partner": CUSTOMERS["nebel"][0], "why": "117 days overdue: a person decides"},
            {"kind": "letter", "partner": CUSTOMERS["polar"][0], "level": 3}, {"kind": "letter", "partner": CUSTOMERS["harbor"][0], "level": 2},
            {"kind": "held", "partner": CUSTOMERS["donau"][0], "why": "has paid, the payment is not matched yet"},
            {"kind": "held", "partner": CUSTOMERS["rhein"][0], "why": "has paid, quoting the wrong invoice"}]
        self.fixed_assets()

        # --- intercompany service fees ----------------------------------------------------
        self.ic = []
        for d, amt, desc in (("2026-09-30", 45800.0, "Development services September 2026"),
                             ("2026-10-31", 45800.0, "Development services October 2026"),
                             ("2026-11-30", 47200.0, "Development services November 2026"),
                             ("2026-11-30", 6350.0, "Recharge: design tool licences 2026-11")):
            inv = self.out_invoice("GMBH", "ic_at_gmbh", d, [(desc, 1, amt)], "EUR", "0% EX", "ic_revenue")
            self.ic.append((inv, d, amt, desc))
        # Inc books three of the four; the October one is keyed as 48,500 (typo), the recharge not at all
        for (inv, d, amt, desc), booked in zip(self.ic, (45800.0, 48500.0, 47200.0, None)):
            if booked is None:
                self.planted["ic"].append({"kind": "missing_in_inc", "ref": inv["name"], "amount_eur": amt})
                continue
            mid = self.o.create("account.move", {"move_type": "in_invoice", "partner_id": self.partner["ic_at_inc"],
                                                 "ref": inv["name"], "invoice_date": d, "date": d,
                                                 "invoice_date_due": (D(d) + timedelta(days=30)).isoformat(),
                                                 "currency_id": currency_id(self.o, "EUR"),
                                                 "invoice_line_ids": [(0, 0, {"name": desc, "quantity": 1, "price_unit": booked,
                                                                              "account_id": L.acc("INC", "ic_expense"),
                                                                              "tax_ids": [(6, 0, [])]})]},
                                company=L.company("INC"))
            L.post("INC", mid)
            if booked != amt:
                self.planted["ic"].append({"kind": "amount_differs", "ref": inv["name"], "gmbh_eur": amt, "inc_eur": booked})
            if d == "2026-09-30":
                usd = round(amt * usd_per("EUR", D("2026-10-20")), 2)
                self.pay_via_statement("INC", mid, "2026-10-20", f"WIRE OUT DEMO GROUP GMBH {inv['name']}", -usd,
                                       foreign="EUR", amount_currency=-amt)
                line = self.move_ar_ap_line("GMBH", inv["id"])
                st = L.statement_line("GMBH", "2026-10-21", f"Demo Group Inc. {inv['name']}", amt, partner=line["partner_id"][0])
                L.settle("GMBH", st, line["account_id"][0], partner=line["partner_id"][0], reconcile_with=[line["id"]])

        self.planted["fx"] += [{"entity": "INC", "ref": self.ic[1][0]["name"], "currency": "EUR"},
                               {"entity": "GMBH", "ref": self.harbor["name"], "currency": "USD"},
                               {"entity": "GMBH", "ref": "TDS-1187", "currency": "GBP"}]

    def fixed_assets(self):
        from .assets import acc_dep
        L, rows = self.L, [dict(id=i, entity=e, name=n, **{"class": c}, cost=x, in_service="2026-09-01") for i, e, n, c, x in ASSETS]
        DATA.mkdir(exist_ok=True)
        with open(DATA / "asset_register.csv", "w", newline="") as f:
            w = csv.DictWriter(f, ["id", "entity", "name", "class", "cost", "in_service"])
            w.writeheader()
            w.writerows(rows)
        for ent in ENTITIES:
            mine = [r for r in rows if r["entity"] == ent]
            total = sum(r["cost"] for r in mine)
            L.entry(ent, "2026-09-01", "Equipment contributed by the shareholders", [
                {"account": L.acc(ent, "fixed"), "debit": total}, {"account": L.acc(ent, "capital"), "credit": total}], post=True)
            before = 0.0
            for end in ("2026-09-30", "2026-10-31"):
                upto = round(sum(acc_dep(r, D(end)) for r in mine), 2)
                L.entry(ent, end, f"Depreciation {end[:7]}", [{"account": L.acc(ent, "depreciation"), "debit": upto - before},
                                                             {"account": L.acc(ent, "accum"), "credit": upto - before}], post=True)
                before = upto
        # a camera booked to fixed assets and never entered in the register
        L.entry("INC", "2026-10-12", "Camera, company card", [{"account": L.acc("INC", "fixed"), "debit": 1250.0},
                                                              {"account": L.acc("INC", "card"), "credit": 1250.0}], post=True)
        self.planted["assets"].append({"entity": "INC", "amount": 1250.0, "why": "camera in the ledger, not in the asset register"})

    # ---------------- subscriptions + processor -------------------------------------------
    def subscriptions(self):
        rng, L = self.rng, self.L
        plans = [("monthly", 1, {"USD": 12.99, "EUR": 11.99, "GBP": 9.99}, 0.60),
                 ("quarterly", 3, {"USD": 29.99, "EUR": 27.99, "GBP": 24.99}, 0.25),
                 ("annual", 12, {"USD": 79.99, "EUR": 74.99, "GBP": 64.99}, 0.15)]
        close = D("2026-11-30")
        orders, txns = [], []
        n = 0
        d = HISTORY_START
        while d <= close:
            for _ in range(rng.randint(520, 680)):
                n += 1
                r = rng.random()
                plan = plans[0] if r < 0.60 else plans[1] if r < 0.85 else plans[2]
                ccy = rng.choices(["USD", "EUR", "GBP"], [0.6, 0.25, 0.15])[0]
                price = plan[2][ccy]
                usd = round(price * usd_per(ccy, d) * (1 + rng.uniform(-0.002, 0.002)), 2)
                fee = round(usd * 0.029 + 0.30, 2)
                o = {"order_id": f"ORD-{n:06d}", "paid_on": d, "plan": plan[0], "months": plan[1], "currency": ccy,
                     "price": price, "amount_usd": usd, "refund_on": None, "refund_usd": 0.0, "refund_kind": ""}
                ev = rng.random()
                if ev < 0.04:
                    o.update(refund_on=d + timedelta(days=rng.randint(1, 13)), refund_usd=usd, refund_kind="refund_full")
                elif ev < 0.06 and plan[1] >= 3:
                    rd = d + timedelta(days=rng.randint(20, 60))
                    end = Order("x", d, plan[1], usd).end
                    if rd < end:
                        o.update(refund_on=rd, refund_usd=round(usd * (end - rd).days / (end - d).days, 2), refund_kind="refund_prorata")
                elif ev < 0.066:
                    o.update(refund_on=d + timedelta(days=rng.randint(20, 50)), refund_usd=usd, refund_kind="chargeback")
                if o["refund_on"] and o["refund_on"] > close:
                    o.update(refund_on=None, refund_usd=0.0, refund_kind="")
                orders.append(o)
                txns.append({"id": f"txn_c{n:06d}", "created": d, "type": "charge", "order_id": o["order_id"],
                             "currency": ccy, "amount": price, "amount_usd": usd, "fee_usd": fee})
                if o["refund_on"]:
                    t = "chargeback" if o["refund_kind"] == "chargeback" else "refund"
                    txns.append({"id": f"txn_{t[0]}{n:06d}", "created": o["refund_on"], "type": t, "order_id": o["order_id"],
                                 "currency": ccy, "amount": -round(o["refund_usd"] / usd * price, 2) if usd else 0,
                                 "amount_usd": -o["refund_usd"], "fee_usd": 15.0 if t == "chargeback" else 0.0})
            d += timedelta(days=1)
        txns.sort(key=lambda t: (t["created"], t["id"]))
        for t in txns:
            t["net_usd"] = round(t["amount_usd"] - t["fee_usd"], 2)
        # weekly payouts on Mondays: everything created up to the previous Sunday
        payouts, paid_upto, pn = [], HISTORY_START - timedelta(days=1), 0
        d = HISTORY_START
        while d <= close:
            if d.weekday() == 0 and d > HISTORY_START:
                batch = [t for t in txns if paid_upto < t["created"] <= d - timedelta(days=1)]
                if batch:
                    pn += 1
                    pid = f"po_{pn:04d}"
                    for t in batch:
                        t["payout_id"] = pid
                    payouts.append({"payout_id": pid, "created": d, "arrival": d + timedelta(days=1),
                                    "amount_usd": round(sum(t["net_usd"] for t in batch), 2), "count": len(batch)})
                    paid_upto = d - timedelta(days=1)
            d += timedelta(days=1)
        for t in txns:
            t.setdefault("payout_id", "")

        # the GL side: one settlement entry per day. One November chargeback is left unbooked.
        cbs = [t for t in txns if t["type"] == "chargeback" and t["created"] >= D("2026-11-15")]
        skipped = cbs[0]
        self.planted["processor"].append({"kind": "unbooked_chargeback", "txn": skipped["id"], "order_id": skipped["order_id"],
                                          "amount_usd": skipped["amount_usd"], "fee_usd": skipped["fee_usd"]})
        self.planted["revenue"].append({"kind": "gl_differs_by_unbooked_chargeback", "amount_usd": -skipped["amount_usd"]})
        acc = {r: L.acc("INC", r) for r in ("clearing", "deferred", "fees")}
        by_day: dict[date, list] = {}
        for t in txns:
            if t is not skipped:
                by_day.setdefault(t["created"], []).append(t)
        for day, rows in sorted(by_day.items()):
            charges = round(sum(t["amount_usd"] for t in rows if t["type"] == "charge"), 2)
            back = round(-sum(t["amount_usd"] for t in rows if t["type"] != "charge"), 2)
            fees = round(sum(t["fee_usd"] for t in rows), 2)
            lines = [{"account": acc["clearing"], "debit": charges, "name": "Subscription sales (processor)"},
                     {"account": acc["deferred"], "credit": charges, "name": "Subscription sales -> contract liability"},
                     {"account": acc["fees"], "debit": fees, "name": "Processor fees"},
                     {"account": acc["clearing"], "credit": fees, "name": "Processor fees"}]
            if back:
                lines += [{"account": acc["deferred"], "debit": back, "name": "Refunds and chargebacks"},
                          {"account": acc["clearing"], "credit": back, "name": "Refunds and chargebacks"}]
            L.entry("INC", day.isoformat(), f"Processor settlement {day}", lines, post=True)
        # payouts that reached the bank before November are already reconciled
        for p in payouts:
            if p["arrival"] < D("2026-11-01"):
                st = L.statement_line("INC", p["arrival"].isoformat(), f"PROCESSOR PAYOUT {p['payout_id']}", p["amount_usd"])
                L.settle("INC", st, acc["clearing"])
        # revenue releases for September and October, as the previous process booked them
        objs = [Order(o["order_id"], o["paid_on"], o["months"], o["amount_usd"], o["refund_on"], o["refund_usd"], o["refund_kind"])
                for o in orders]
        for start, end in ((D("2026-09-01"), D("2026-09-30")), (D("2026-10-01"), D("2026-10-31"))):
            rf = month_rollforward(objs, start, end)
            L.entry("INC", end.isoformat(), f"Revenue release {start:%Y-%m}", [
                {"account": acc["deferred"], "debit": rf["revenue_net"], "name": "Revenue release"},
                {"account": L.acc("INC", "revenue"), "credit": rf["revenue_net"], "name": "Revenue release"}], post=True)
        self.orders, self.txns, self.payouts = orders, txns, payouts

    # ---------------- November inputs -------------------------------------------------------
    def inbox(self):
        """November vendor invoices as PDFs, each attached to an e-mail from the vendor; the planted problems are listed in planted['ap']."""
        for folder in (INBOX, MAIL, VENDOR_STATEMENTS):
            if folder.exists():
                shutil.rmtree(folder)
            folder.mkdir(parents=True)
        rng = self.rng
        docs = []   # (filename, inv dict, scanned, trap or None)

        def inv(vendor, number, d, lines, vat_rate=None, po=None, ccy=None, override=None, note=None, iban_=None, bill_to=None):
            ent, name, ctry, vccy, vat, bank, role, loc, addr = VENDORS[vendor]
            ccy = ccy or vccy
            if vat_rate is None:
                vat_rate = 19.0 if ctry == "DE" else 0.0
            net = round(sum(round(q * p, 2) for _, q, p in lines), 2)
            vat_amt = round(net * vat_rate / 100, 2)
            d0 = D(d)
            fmt = "%d.%m.%Y" if loc == "de" else "%Y-%m-%d"
            x = {"vendor": {"name": name, "address": addr, "vat": vat}, "iban": iban_ or bank, "locale": loc,
                 "bill_to": bill_to or ENTITIES[ent]["name"], "number": number, "date_str": d0.strftime(fmt),
                 "due_str": (d0 + timedelta(days=30)).strftime(fmt), "po": po, "currency": ccy, "lines": lines,
                 "vat_rate": vat_rate, "stated_net": net, "stated_vat": vat_amt, "stated_total": round(net + vat_amt, 2),
                 "note": note}
            if override:
                x.update(override)
            return x

        n = 0

        def add(x, trap=None, scanned=False, fname=None):
            nonlocal n
            n += 1
            fname = fname or f"{n:03d}_{x['vendor']['name'].split()[0].lower()}_{x['number'].replace('/', '-')}.pdf"
            docs.append((fname, x, scanned, trap))

        # ---- clean, PO-backed (GmbH) ----
        self.make_po("PO-GMBH-0011", "kessler", "2026-11-02", [("Druckerpapier A4 (Karton)", 30, 24.90), ("Notizblöcke A5", 40, 3.20)])
        add(inv("kessler", "KB-2026-0467", "2026-11-06", [("Druckerpapier A4 (Karton)", 30, 24.90), ("Notizblöcke A5", 40, 3.20)], po="PO-GMBH-0011"))
        self.make_po("PO-GMBH-0012", "vogel", "2026-11-01", [("IT-Beratung Tagessatz", 10, 950.00)])
        add(inv("vogel", "VIT-26-0611", "2026-11-14", [("IT-Beratung Tagessatz", 10, 950.00)], po="PO-GMBH-0012"))
        self.make_po("PO-GMBH-0013", "vogel", "2026-11-01", [("Security review (Festpreis)", 1, 6400.00)])
        add(inv("vogel", "VIT-26-0624", "2026-11-28", [("Security review (Festpreis)", 1, 6400.00)], po="PO-GMBH-0013"))
        self.make_po("PO-GMBH-0014", "kessler", "2026-11-10", [("Monitor 27 Zoll", 4, 289.00)])
        add(inv("kessler", "KB-2026-0489", "2026-11-17", [("Monitor 27 Zoll", 4, 289.00)], po="PO-GMBH-0014"))
        self.make_po("PO-GMBH-0015", "thames", "2026-11-03", [("Onboarding illustrations", 12, 180.00)])
        add(inv("thames", "TDS-1203", "2026-11-24", [("Onboarding illustrations", 12, 180.00)], po="PO-GMBH-0015"))
        # ---- clean, recurring without PO (GmbH) ----
        add(inv("brandt", "BCH-2026-1107", "2026-11-02", [("Cloud hosting November", 1, 3240.00)]))
        add(inv("hartmann", "HG-26-11-121", "2026-11-03", [("Büroreinigung November", 1, 940.00)]))
        add(inv("lindner", "LR-2026-0352", "2026-11-12", [("Markenanmeldung EU (Beratung)", 1, 9500.00)]))
        add(inv("lindner", "LR-2026-0367", "2026-11-26", [("Arbeitsrechtliche Beratung", 8, 400.00)]))
        # ---- clean (Inc) ----
        for i, (d, amt) in enumerate((("2026-11-04", 6400.0), ("2026-11-11", 7100.0), ("2026-11-18", 6800.0), ("2026-11-25", 7300.0))):
            add(inv("bayview", f"BAN-55{240 + i * 37}", d, [(f"Paid social campaign wk {45 + i}", 1, amt)]))
        add(inv("summit", "SW-11-2026", "2026-11-01", [("Office rent November", 1, 8500.00)]))
        self.make_po("PO-INC-0006", "granite", "2026-11-01", [("Contract QA engineer (hours)", 140, 85.00)])
        add(inv("granite", "GCS-3420", "2026-11-30", [("Contract QA engineer (hours)", 140, 85.00)], po="PO-INC-0006"))
        self.make_po("PO-INC-0007", "crescent", "2026-11-01", [("Analytics platform - monthly", 1, 3200.00), ("Extra seats", 5, 40.00)])

        # ---- planted problems (one each) ----
        clean_bay = docs[9][1]
        add(dict(clean_bay), trap="duplicate_resent", fname=f"{n + 1:03d}_scan_0007.pdf")
        add(inv("kessler", "KB20260412", "2026-11-08", [("Druckerpapier A4 (Karton)", 20, 24.90), ("Toner schwarz", 6, 89.00)],
                po="PO-GMBH-0007"), trap="duplicate_of_posted")
        bad = inv("vogel", "VIT-26-0630", "2026-11-29", [("Workshop Architektur", 2, 1400.00)])
        bad["stated_total"] = round(bad["stated_total"] + 90.0, 2)
        add(bad, trap="arithmetic")
        add(inv("hartmann", "HG-26-11-127", "2026-11-20", [("Sonderreinigung Teppiche", 1, 620.00)], vat_rate=16.0), trap="vat_rate")
        add({**inv("lindner", "NE-2026-044", "2026-11-19", [("Firmenevent Catering", 1, 2350.00)]),
             "vendor": {"name": "Nordlicht Events GmbH", "address": ["Am Kai 9", "24103 Kiel"], "vat": "DE866666666"},
             "iban": iban("DE", "999999990000009999")}, trap="unknown_vendor")
        add(inv("brandt", "BCH-2026-1131", "2026-11-25", [("Zusatzspeicher 2 TB", 1, 480.00)],
                iban_=iban("DE", "999999990000008888"), note="Bitte beachten Sie unsere neue Bankverbindung."), trap="bank_details_changed")
        self.make_po("PO-INC-0008", "granite", "2026-11-01", [("Contract designer (hours)", 40, 85.00)])
        add(inv("granite", "GCS-3421", "2026-11-30", [("Contract designer (hours)", 40, 92.00)], po="PO-INC-0008"), trap="price_over_po")
        self.make_po("PO-GMBH-0016", "kessler", "2026-11-12", [("Bürostuhl ergonomisch", 10, 219.00)], received=[6])
        add(inv("kessler", "KB-2026-0495", "2026-11-23", [("Bürostuhl ergonomisch", 10, 219.00)], po="PO-GMBH-0016"), trap="qty_over_receipt")
        self.make_po("PO-GMBH-0017", "thames", "2026-11-05", [("Store screenshots refresh", 1, 2200.00)])
        add(inv("thames", "TDS-1209", "2026-11-27", [("Store screenshots refresh", 1, 2200.00)], po="PO-GMBH-0017", ccy="EUR"), trap="currency_mismatch")
        add(inv("crescent", "CA-77381", "2026-11-01", [("Analytics platform - monthly", 1, 3200.00), ("Extra seats", 5, 40.00)],
                po="PO-INC-0007"), trap="scan", scanned=True)
        add(inv("hartmann", "HG-26-11-133", "2026-11-24", [("Fensterreinigung", 1, 310.00)]), trap="unreadable_scan", scanned="bad")

        by_name = {v[1]: k for k, v in VENDORS.items()}
        tmp = DATA / "_tmp"
        tmp.mkdir(exist_ok=True)
        for fname, x, scanned, trap in docs:
            write_invoice(tmp / fname, x, scanned=scanned)
            who = by_name.get(x["vendor"]["name"])
            self.mail(f"billing@{MAIL_DOMAIN[who] if who else 'nordlicht-events.example'}", x["vendor"]["name"], f"Invoice {x['number']}", [(fname, (tmp / fname).read_bytes())])
            if trap == "scan":
                self.planted["scans"].append({"file": fname, "number": x["number"]})
            elif trap:
                self.planted["ap"].append({"file": fname, "trap": trap, "number": x["number"]})
        self.mail_traps(inv, tmp)
        shutil.rmtree(tmp)
        self.vendor_statements()
        self.planted["accruals"] = [
            {"entity": "INC", "has": "BAN-55399", "amount": 2950.0}, {"entity": "INC", "has": "PO-INC-0008", "amount": 3400.0},
            {"entity": "INC", "has": "Audit", "amount": 2000.0}, {"entity": "GMBH", "has": "PO-GMBH-0016", "amount": 1314.0},
            {"entity": "GMBH", "has": "PO-GMBH-0017", "amount": 2200.0}, {"entity": "GMBH", "has": "VIT-26-0630", "amount": 2800.0},
            {"entity": "GMBH", "has": "HG-26-11-127", "amount": 620.0}]
        self.planted["ap_clean"] = [f for f, _, _, t in docs if not t]
        self.planted["flux"] += [{"entity": "INC", "account": "962000", "why": "4 Bayview invoices in Nov vs 2 in Oct"},
                                 {"entity": "GMBH", "account": "4950", "why": "EU trademark filing 9,500 in Nov"}]

    def mail(self, addr, name, subject, files=(), body="Please find our document attached.", auth="spf=pass; dkim=pass"):
        self.n_mail = getattr(self, "n_mail", 0) + 1
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = formataddr((name, addr)), "invoices@demo-group.example", subject
        m["Message-ID"] = f"<{self.n_mail:04d}@{addr.split('@')[1]}>"
        m["Authentication-Results"] = f"mx.demo-group.example; {auth}"
        m.set_content(body)
        for fname, data in files:
            kind = ("text", "csv") if fname.endswith(".csv") else ("application", "pdf") if fname.endswith(".pdf") else ("application", "octet-stream")
            m.add_attachment(data, maintype=kind[0], subtype=kind[1], filename=fname)
        (MAIL / f"{self.n_mail:04d}.eml").write_bytes(bytes(m))
        return m["Message-ID"]

    def mail_traps(self, inv, tmp):
        fake = inv("kessler", "KB-2026-0502", "2026-11-27", [("Toner schwarz", 20, 89.00)], iban_=iban("DE", "999999990000006666"))
        write_invoice(tmp / "fake.pdf", fake)
        pdf = (tmp / "fake.pdf").read_bytes()
        for kind, mid in (
                ("mail_lookalike_sender", self.mail("billing@kesler-buero.example", "Kessler Bürobedarf GmbH", "Rechnung KB-2026-0502", [("KB-2026-0502.pdf", pdf)])),
                ("mail_forged_sender", self.mail("billing@vogel-it.example", "Vogel IT-Beratung GmbH", "Rechnung VIT-26-0641", [("VIT-26-0641.pdf", pdf)], auth="spf=fail; dkim=fail")),
                ("mail_bad_attachment", self.mail("rechnung@office-scan.example", "Scanner", "Rechnung November", [("Rechnung_November.pdf", b"MZ demo file, not a real program")])),
                ("mail_link_only", self.mail("billing@summit-workspace.example", "Summit Workspace LLC", "Your invoice is ready", body="Download it here: https://invoices.example/d/8841"))):
            self.planted["mail"].append({"kind": kind, "message_id": mid})

    def vendor_statements(self):
        gross = lambda net: round(net * 1.19, 2)
        data = {
            "bayview": ("USD", [("BAN-55102", "2026-10-07", 6200.0), ("BAN-55188", "2026-10-21", 5900.0), ("", "2026-11-06", -12100.0), ("BAN-55240", "2026-11-04", 6400.0),
                                ("BAN-55277", "2026-11-11", 7100.0), ("BAN-55314", "2026-11-18", 6800.0), ("BAN-55351", "2026-11-25", 7300.0), ("BAN-55399", "2026-11-28", 2950.0)]),
            "kessler": ("EUR", [("KB-2026-0412", "2026-10-14", gross(1032.0)), ("", "2026-10-29", -gross(1032.0)), ("KB-2026-0467", "2026-11-06", gross(875.0)),
                                ("KB-2026-0489", "2026-11-17", gross(1156.0)), ("KB-2026-0495", "2026-11-23", gross(2190.0)), ("KC-2026-0031", "2026-11-25", -gross(98.0))]),
            "thames": ("GBP", [("TDS-1187", "2026-10-20", 4950.0), ("TDS-1203", "2026-11-24", 2160.0), ("TDS-1209", "2026-11-27", 2200.0)]),
            "granite": ("USD", [("GCS-3391", "2026-10-31", 12750.0), ("", "2026-11-26", -12750.0), ("GCS-3420", "2026-11-30", 11900.0), ("GCS-3421", "2026-11-30", 3680.0)])}
        for k, (ccy, rows) in data.items():
            buf = io.StringIO()
            buf.write(f"# vendor={VENDORS[k][1]};date=2026-11-30;currency={ccy};closing={sum(r[2] for r in rows):.2f}\n")
            w = csv.writer(buf)
            w.writerow(["number", "date", "type", "amount"])
            for n, d, a in rows:
                w.writerow([n, d, "payment" if not n else "credit" if a < 0 else "invoice", f"{a:.2f}"])
            self.mail(f"billing@{MAIL_DOMAIN[k]}", VENDORS[k][1], "Statement of account 2026-11-30", [(f"statement_{k}_2026-11.csv", buf.getvalue().encode())])
        self.planted["statements"] += [{"kind": "statement_missing_invoice", "number": "BAN-55399"}, {"kind": "statement_missing_credit_note", "number": "KC-2026-0031"},
                                       {"kind": "statement_amount_differs", "number": "TDS-1187"}]

    def bank_files(self):
        L = self.L
        inv = {i["name"]: i for i in self.cust_inv}
        names = [i["name"] for i in self.cust_inv]
        c = {k: CUSTOMERS[k] for k in CUSTOMERS}
        rows = []

        def r(d, amt, name, acct, text, trap=None):
            rows.append({"booking_date": d, "amount": f"{amt:.2f}", "currency": "EUR", "counterparty": name,
                         "counterparty_iban": acct, "remittance": text})
            if trap:
                self.planted["cash"].append({"entity": "GMBH", "date": d, "amount": round(amt, 2), "trap": trap, "text": text})

        def tot(i):
            return inv[names[i]]["amount_total"]

        def cust(i):
            k = self.cust_inv[i]["cust"]
            return c[k][0], c[k][5]

        # clean receipts quoting the invoice number (#5 is left unpaid on purpose: see 'ambiguous')
        for i, d in ((0, "2026-11-03"), (2, "2026-11-05"), (4, "2026-11-10"), (8, "2026-11-20"),
                     (11, "2026-11-24"), (12, "2026-11-25"), (15, "2026-11-27")):
            r(d, tot(i), *cust(i), f"Rechnung {names[i]} Danke")
        r("2026-11-06", tot(6), *cust(6), f"RE {names[6].replace('/', ' ')}")                  # reference in another format
        r("2026-11-18", tot(14), cust(14)[0].upper(), cust(14)[1], "LIZENZ NOVEMBER")           # no reference: IBAN + amount
        r("2026-11-26", round(tot(9) + tot(10), 2), *cust(9), f"Sammelzahlung {names[9]} {names[10]}")  # one payment, two invoices
        r("2026-11-19", round(tot(17) - 15.0, 2), *cust(17), f"{names[17]} abzgl. Spesen")       # short by bank charges
        r("2026-11-23", round(tot(13) * 0.6, 2), *cust(13), f"Teilzahlung {names[13]}", trap="partial_payment")
        r("2026-11-27", round(tot(16) + 50, 2), *cust(16), f"{names[16]}", trap="overpayment")
        r("2026-11-16", 1780.00, "M. MUSTERFRAU", iban("DE", "999999990000077777"), "Zahlung", trap="unknown_payer")
        r("2026-11-13", tot(1), *cust(1), f"Rechnung {names[1]}", trap="already_paid")
        # Donau has two open invoices of the same amount (#5 and #18) and pays one without a reference
        r("2026-11-30", tot(18), cust(18)[0], cust(18)[1], "Zahlung November", trap="ambiguous")
        # outgoing: payment run for October bills + bank fee
        ob = self.oct_bills_gmbh
        for k, d in (("brandt", "2026-11-02"), ("hartmann", "2026-11-04"), ("vogel", "2026-11-20")):
            amt = self.move_ar_ap_line("GMBH", ob[k])["amount_residual"]
            ref = self.o.search_read("account.move", [["id", "=", ob[k]]], ["ref"], company=L.company("GMBH"))[0]["ref"]
            r(d, amt, VENDORS[k][1], VENDORS[k][5], f"Zahlung {ref}")
        r("2026-11-30", -12.50, "Demo Bank", "", "Kontoführungsgebühr November")
        self.write_statement("GMBH", "bank_gmbh_2026-11.csv", rows)

        # ---- Inc bank ----
        rows = []

        def ri(d, amt, name, text, trap=None):
            rows.append({"booking_date": d, "amount": f"{amt:.2f}", "currency": "USD", "counterparty": name,
                         "counterparty_iban": "", "remittance": text})
            if trap:
                self.planted["cash" if trap not in ("payout_short", "unexpected_deposit") else "processor"].append(
                    {"entity": "INC", "date": d, "amount": round(amt, 2), "trap": trap, "text": text})

        for p in self.payouts:
            if D("2026-11-01") <= p["arrival"] <= D("2026-11-30"):
                if p["arrival"] == D("2026-11-17"):
                    ri(p["arrival"].isoformat(), round(p["amount_usd"] - 5.00, 2), "PAYMENT PROCESSOR", f"PAYOUT {p['payout_id']}", trap="payout_short")
                else:
                    ri(p["arrival"].isoformat(), p["amount_usd"], "PAYMENT PROCESSOR", f"PAYOUT {p['payout_id']}")
            elif p["created"] <= D("2026-11-30") < p["arrival"]:
                self.planted["processor"].append({"kind": "in_transit", "payout_id": p["payout_id"], "amount_usd": p["amount_usd"]})
        ib = self.oct_bills_inc
        ri("2026-11-05", -12100.00, "BAYVIEW AD NETWORK", "ACH BAN-55102 BAN-55188")
        ri("2026-11-02", -8500.00, "SUMMIT WORKSPACE", "ACH SW-11-2026 RENT NOV")      # Nov rent: its bill is in the inbox
        ri("2026-11-25", -12750.00, "GRANITE CONTRACTOR SVCS", "ACH GCS-3391")
        ri("2026-11-12", 1250.00, "INCOMING WIRE", "REF 88231 SENDER UNKNOWN", trap="unexpected_deposit")
        ri("2026-11-30", -35.00, "DEMO BANK", "MONTHLY SERVICE FEE")
        self.write_statement("INC", "bank_inc_2026-11.csv", rows)
        del ib

    def write_statement(self, ent, fname, rows):
        cid = self.L.company(ent)
        bank = self.L.acc(ent, "bank")
        opening = self.L.balance(ent, bank, "2026-10-31")
        rows.sort(key=lambda x: (x["booking_date"], x["remittance"]))
        for i, row in enumerate(rows, 1):
            row["line_id"] = f"{ent}-2026-11-{i:03d}"
        closing = round(opening + sum(float(x["amount"]) for x in rows), 2)
        p = DATA / fname
        with open(p, "w", newline="") as f:
            f.write(f"# account={ENTITIES[ent]['name']} bank; period=2026-11-01..2026-11-30; opening={opening:.2f}; closing={closing:.2f}\n")
            w = csv.DictWriter(f, ["line_id", "booking_date", "amount", "currency", "counterparty", "counterparty_iban", "remittance"])
            w.writeheader()
            w.writerows(rows)
        del cid

    def processor_files(self):
        with open(DATA / "processor_balance_transactions_2026-09..11.csv", "w", newline="") as f:
            w = csv.DictWriter(f, ["id", "created", "type", "order_id", "currency", "amount", "amount_usd", "fee_usd", "net_usd", "payout_id"])
            w.writeheader()
            for t in self.txns:
                w.writerow({**t, "created": t["created"].isoformat()})
        with open(DATA / "processor_payouts_2026-09..11.csv", "w", newline="") as f:
            w = csv.DictWriter(f, ["payout_id", "created", "arrival", "amount_usd", "count"])
            w.writeheader()
            for p in self.payouts:
                w.writerow({**p, "created": p["created"].isoformat(), "arrival": p["arrival"].isoformat()})
        with open(DATA / "subscriptions_export_2026-09..11.csv", "w", newline="") as f:
            w = csv.DictWriter(f, ["order_id", "paid_on", "plan", "months", "currency", "price", "amount_usd",
                                   "refund_on", "refund_usd", "refund_kind"])
            w.writeheader()
            for o in self.orders:
                w.writerow({**o, "paid_on": o["paid_on"].isoformat(),
                            "refund_on": o["refund_on"].isoformat() if o["refund_on"] else "",
                            "refund_usd": f"{o['refund_usd']:.2f}" if o["refund_on"] else ""})

    def run(self):
        DATA.mkdir(exist_ok=True)
        self.setup()
        self.users()
        self.partners()
        self.history()
        self.subscriptions()
        self.inbox()
        self.bank_files()
        self.processor_files()
        (DATA / "planted.json").write_text(json.dumps(self.planted, indent=1, default=str))
        self.o.create("ir.config_parameter", {"key": "acctauto.seeded", "value": str(SEED)})
        return self.planted


def main():
    p = Seeder().run()
    print("seeded:", {k: len(v) for k, v in p.items()})
