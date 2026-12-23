"""Accounting frameworks as data: rules/frameworks.json holds the rules, this module applies them.

One framework is the reporting framework (policy.json): its entries are drafted in Odoo. The others are
calculated side by side from the same data (the "GAAP bridge"), so a controller can see what changes
between IFRS, Swiss GAAP FER, the Swiss Code of Obligations, US GAAP, HGB and the rest.
"""
from __future__ import annotations

import json
from datetime import date

from .config import CLOSE_DATE, ENTITIES, POLICY_FILE, RULES, convert, load_policy, policy_sha256

BUCKETS = [("current", 0), ("1-30", 30), ("31-60", 60), ("61-90", 90), (">90", 10**9)]


def load() -> dict:
    d = json.loads((RULES / "frameworks.json").read_text())
    return d["frameworks"]


def active() -> str:
    key = load_policy()["framework"]
    if key not in load():
        raise SystemExit(f"policy.json names an unknown framework '{key}'")
    return key


def params(topic: str, key: str | None = None) -> dict:
    return load()[key or active()]["rules"][topic]["params"]


def ref(topic: str, key: str | None = None) -> str:
    return load()[key or active()]["rules"][topic]["ref"]


# ---- receivables ------------------------------------------------------------------------------
def bucket(days_overdue: int) -> str:
    return next(name for name, top in BUCKETS if days_overdue <= top)


def allowance(p: dict, items: list[dict]) -> float:
    """items: {net, days_overdue, domestic}. `net` excludes VAT, which is recovered when a debt goes bad."""
    total = 0.0
    for it in items:
        b = bucket(it["days_overdue"])
        if p["method"] == "matrix":
            pct = p["rates"][b]
        elif p["method"] == "flat_tax":
            pct = p["domestic"] if it["domestic"] else p["foreign"]
        elif p["method"] == "specific_general":
            pct = p["specific"].get(b, p["general"])
        else:
            raise ValueError(f"unknown receivables method {p['method']}")
        total += it["net"] * pct / 100
    return round(total, 2)


# ---- fixed assets -------------------------------------------------------------------------------
def months_used(in_service: date, upto: date) -> int:
    """Full months in use, counting the month of purchase; `upto` is a month end."""
    return max(0, (upto.year - in_service.year) * 12 + upto.month - in_service.month + 1)


def accumulated(p: dict, cost: float, klass: str, in_service: date, upto: date) -> float:
    n = months_used(in_service, upto)
    if n == 0:
        return 0.0
    if cost <= p["low_value"]:
        return round(cost, 2)                                # low-value item: expensed at once
    if p["method"] == "straight_line":
        return round(min(cost, cost * n / (p["life"][klass] * 12)), 2)
    rate = p["rates"][klass] / 100 if p["method"] == "declining" else 2 / p["life"][klass]
    book = cost
    while n > 0:                                             # rate on the book value at the start of each year of use
        m = min(n, 12)
        book -= book * rate * m / 12
        n -= m
    return round(cost - book, 2)


# ---- currency -------------------------------------------------------------------------------------
def fx_in_profit(p: dict, diff: float) -> float:
    return min(diff, 0.0) if p["gains"] == "deferred" else diff


# ---- bridge ---------------------------------------------------------------------------------------
def bridge(receivables: dict, assets: list[dict], fx: dict) -> dict:
    """Result to date per framework against the reporting framework. Same data, different rules."""
    base_key, out = active(), {}
    for key in load():
        ents, group = {}, 0.0
        for ent, e in ENTITIES.items():
            def effect(k):
                ap, dp, xp = params("receivables", k), params("fixed_assets", k), params("fx", k)
                return {"allowance": -allowance(ap, receivables.get(ent, [])),
                        "depreciation": -round(sum(accumulated(dp, a["cost"], a["class"], date.fromisoformat(a["in_service"]), CLOSE_DATE)
                                                   for a in assets if a["entity"] == ent), 2),
                        "fx": round(sum(fx_in_profit(xp, i["diff"]) for i in fx.get(ent, {}).get("all_items", [])), 2)}
            mine, ref_ = effect(key), effect(base_key)
            diff = round(sum(mine.values()) - sum(ref_.values()), 2)
            ents[ent] = {**mine, "profit_difference": diff, "currency": e["currency"]}
            group += convert(diff, e["currency"], "USD", CLOSE_DATE)
        out[key] = {"entities": ents, "group_profit_difference_usd": round(group, 2)}
    return {"reporting": base_key, "frameworks": out}


def use(key: str, who, audit) -> str:
    """Switch the reporting framework. Only before this period's framework-dependent entries exist."""
    if not who.controller:
        raise PermissionError(f"only a controller can change the reporting framework: {who} is not one")
    if key not in load():
        raise SystemExit(f"unknown framework '{key}'. Choose from: {', '.join(load())}")
    busy = [f"P-{r['id']}" for r in audit.proposals() if r["status"] in ("proposed", "approved")
            and r["natural_key"].split(":")[0] in ("fx", "ecl", "dep")]
    if busy:
        raise SystemExit(f"refused: {', '.join(busy)} were already prepared under '{active()}' for this period. "
                         f"Switch before a close starts; `frameworks` compares all of them without switching.")
    old, p = active(), json.loads(POLICY_FILE.read_text())
    p["framework"] = key
    POLICY_FILE.write_text(json.dumps(p, indent=2, ensure_ascii=False) + "\n")
    who.o.gate("approve_policy", policy_sha256(), p["version"])     # if this fails, the new file stays unapproved and nothing runs
    audit.log(str(who), "framework", key, f"reporting framework changed from {old} to {key}")
    return f"reporting framework is now {load()[key]['name']}, approved by {who}. Opening balances need a one-off restatement: the tie-out checks will show it."
