"""Receivables: ageing, credit loss allowance (ECL or the framework's equivalent) and payment reminders."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from email.message import EmailMessage

from .audit import Audit
from .config import CLOSE_DATE, ENTITIES, OUT, approver_role, convert, load_policy
from .frameworks import allowance, bucket, params, ref
from .ledger import Ledger


def ageing(L: Ledger, ent: str) -> list[dict]:
    """Open customer invoices at the close date, without intercompany. Amounts in the company currency at the closing rate."""
    cid, base = L.company(ent), ENTITIES[ent]["currency"]
    acc = ENTITIES[ent]["acc"]
    ic = L.acc(ent, "ic_receivable") if "ic_receivable" in acc else None
    lines = [i for i in L.open_items(ent, ("asset_receivable",), upto=CLOSE_DATE.isoformat())
             if i["account_id"][0] != ic and abs(i["amount_residual_currency"]) >= 0.005 and i["partner_id"]]
    if not lines:
        return []
    moves = {m["id"]: m for m in L.o.search_read("account.move", [["id", "in", [i["move_id"][0] for i in lines]]],
                                               ["amount_untaxed", "amount_total"], company=cid)}
    partners = {p["id"]: p for p in L.o.search_read("res.partner", [["id", "in", [i["partner_id"][0] for i in lines]]],
                                                    ["country_code", "email"], company=cid)}
    out = []
    for i in lines:
        m, p = moves[i["move_id"][0]], partners[i["partner_id"][0]]
        ccy = i["currency_id"][1]
        gross = round(convert(i["amount_residual_currency"], ccy, base, CLOSE_DATE), 2)
        due = i["date_maturity"] or i["date"]
        days = (CLOSE_DATE - date.fromisoformat(due)).days
        share = m["amount_untaxed"] / m["amount_total"] if m["amount_total"] else 1.0
        out.append({"line": i["id"], "invoice": i["move_name"], "partner_id": i["partner_id"][0], "partner": i["partner_id"][1],
                    "email": p["email"] or "", "country": p["country_code"], "domestic": p["country_code"] == ENTITIES[ent]["country"],
                    "due": due, "days_overdue": max(days, 0), "bucket": bucket(days), "currency": ccy,
                    "open_fc": round(i["amount_residual_currency"], 2), "gross": gross, "net": round(gross * share, 2)})
    return sorted(out, key=lambda r: -r["days_overdue"])


def credit_loss(L: Ledger, audit: Audit, run_id: str) -> dict:
    from .monthend import _draft_entry_proposal
    res = {}
    for ent in ENTITIES:
        items = ageing(L, ent)
        target = allowance(params("receivables"), items)
        booked = -L.balance(ent, L.acc(ent, "allowance"), CLOSE_DATE.isoformat())
        nk = f"ecl:{ent}:2026-11"
        prior = audit.proposal(nk)
        by = defaultdict(lambda: {"gross": 0.0, "net": 0.0, "n": 0})
        for i in items:
            by[i["bucket"]]["gross"] += i["gross"]; by[i["bucket"]]["net"] += i["net"]; by[i["bucket"]]["n"] += 1
        res[ent] = {"items": items, "buckets": {k: {"n": v["n"], "gross": round(v["gross"], 2), "net": round(v["net"], 2)} for k, v in by.items()},
                    "required": target, "booked": round(booked, 2), "rule": ref("receivables"),
                    "status": prior["status"] if prior else ("nothing to book" if abs(target - booked) < 0.01 else "proposed")}
        change = round(target - booked, 2)
        if abs(change) < 0.01 or (prior and prior["status"] in ("proposed", "approved")):
            continue
        exp, alw = L.acc(ent, "bad_debt"), L.acc(ent, "allowance")
        d, c = (exp, alw) if change > 0 else (alw, exp)
        _draft_entry_proposal(L, audit, run_id, nk, ent, f"Credit loss allowance {ent} Nov 2026: required {target:,.2f}, change {change:+,.2f}",
                              "Credit loss allowance 2026-11", [{"account": d, "debit": abs(change)}, {"account": c, "credit": abs(change)}],
                              f"{ref('receivables')}: {json.dumps(params('receivables'))}", extra={"required": target}, amount=abs(change))
    return res


TEXT = {
    "de": {1: ("Zahlungserinnerung", "sicher ist es Ihrer Aufmerksamkeit entgangen: Die folgenden Rechnungen sind noch offen. Bitte überweisen Sie den Betrag in den nächsten 7 Tagen."),
           2: ("Zweite Zahlungserinnerung", "auf unsere Erinnerung haben wir noch keinen Zahlungseingang festgestellt. Bitte begleichen Sie die folgenden Rechnungen innerhalb von 7 Tagen oder melden Sie sich bei uns."),
           3: ("Letzte Mahnung", "die folgenden Rechnungen sind trotz Erinnerung weiterhin offen. Bitte zahlen Sie innerhalb von 7 Tagen. Danach prüfen wir weitere Schritte."),
           "hello": "Guten Tag,", "row": "{inv}, fällig am {due}: {amt} {ccy}", "total": "Summe", "bye": "Falls Sie bereits gezahlt haben, betrachten Sie dieses Schreiben bitte als gegenstandslos.\n\nFreundliche Grüße\nBuchhaltung, {co}"},
    "en": {1: ("Payment reminder", "the invoices below are still open and may have been overlooked. Please pay within the next 7 days."),
           2: ("Second payment reminder", "we have not yet received payment for the invoices below. Please pay within 7 days, or contact us if something is unclear."),
           3: ("Final reminder", "the invoices below remain unpaid despite our reminders. Please pay within 7 days. After that we will consider further steps."),
           "hello": "Hello,", "row": "{inv}, due {due}: {amt} {ccy}", "total": "Total", "bye": "If you have already paid, please ignore this message.\n\nKind regards\nAccounts receivable, {co}"}}


def letter(ent: str, partner: str, email: str, country: str, level: int, items: list[dict]) -> EmailMessage:
    t = TEXT["de" if country in ("DE", "AT") else "en"]
    subject, body = t[level]
    tot = defaultdict(float)
    rows = []
    for i in items:
        rows.append(t["row"].format(inv=i["invoice"], due=i["due"], amt=f"{i['open_fc']:,.2f}", ccy=i["currency"]))
        tot[i["currency"]] += i["open_fc"]
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = "ar@demo-group.example", email, f"{subject}: {', '.join(i['invoice'] for i in items)}"
    m.set_content(f"{partner}\n\n{t['hello']}\n\n{body}\n\n" + "\n".join(rows) + f"\n\n{t['total']}: "
                  + ", ".join(f"{v:,.2f} {c}" for c, v in tot.items()) + "\n\n" + t["bye"].format(co=ENTITIES[ent]["name"]) + "\n")
    return m


def dunning(L: Ledger, audit: Audit, run_id: str) -> dict:
    """Propose reminders. Nobody is reminded while the bank holds money from them that is not explained yet."""
    pol, out = load_policy()["dunning"], {"letters": [], "held": [], "collections": []}
    if audit.proposals(status="proposed", kind="bank_match"):
        return {**out, "note": "waiting: bank matches are not approved yet, so some invoices may already be paid"}
    ent = "GMBH"
    unexplained = [e for e in audit.exceptions(entity=ent) if e["natural_key"].startswith("bank:")]
    groups = defaultdict(list)
    for i in ageing(L, ent):
        if i["days_overdue"] >= pol["levels"][0]["days"]:
            groups[i["partner"]].append(i)
    for partner, items in groups.items():
        worst = max(i["days_overdue"] for i in items)
        total = round(sum(i["gross"] for i in items), 2)
        if total < pol["min_amount"]:
            continue
        mine = [e for e in unexplained if partner.lower() in e["title"].lower()]
        row = {"partner": partner, "days_overdue": worst, "amount": total, "invoices": [i["invoice"] for i in items]}
        if mine:
            out["held"].append({**row, "because": ", ".join(f"E-{e['id']} {e['kind']}" for e in mine)})
            continue
        if worst >= pol["collections_days"]:
            out["collections"].append(row)
            audit.exception(run_id, f"dun:collections:{partner}", "collections_decision", ent, "high",
                            f"{partner}: {total:,.2f} EUR open, {worst} days overdue. Reminders are exhausted: decide on collection, payment plan or write-off",
                            ", ".join(row["invoices"]), total, "EUR", "receivables")
            continue
        level = max(v["level"] for v in pol["levels"] if worst >= v["days"])
        audit.propose(run_id, f"dun:{ent}:{items[0]['partner_id']}:{CLOSE_DATE}:{level}", "dunning", ent,
                      f"Reminder level {level} to {partner}: {total:,.2f} EUR, {worst} days overdue", total, "EUR", approver_role(total),
                      "odoo", "", f"level {level} from {next(v['days'] for v in pol['levels'] if v['level'] == level)} days overdue; no unexplained bank line",
                      {"partner": partner, "email": items[0]["email"], "country": items[0]["country"], "level": level,
                       "items": [{k: i[k] for k in ("line", "invoice", "due", "open_fc", "currency")} for i in items]})
        out["letters"].append({**row, "level": level})
    audit.resolve_stale(run_id, "dun:")
    return out


def release_letter(L: Ledger, ent: str, pay: dict, pid: int) -> str:
    """Called on approval: the invoices must still be open for the same amounts. Writes the e-mail, does not send it."""
    now = {r["id"]: round(r["amount_residual_currency"], 2) for r in L.o.search_read(
        "account.move.line", [["id", "in", [i["line"] for i in pay["items"]]]], ["amount_residual_currency"], company=L.company(ent))}
    if any(now.get(i["line"]) != i["open_fc"] for i in pay["items"]):
        raise ValueError("an invoice was paid or changed since the reminder was prepared: re-run")
    box = OUT / "outbox"
    box.mkdir(parents=True, exist_ok=True)
    f = box / f"reminder_P-{pid}_level{pay['level']}.eml"
    f.write_bytes(bytes(letter(ent, pay["partner"], pay["email"], pay["country"], pay["level"], pay["items"])))
    return f"reminder {f.name} placed in the outbox (not sent by the demo)"
