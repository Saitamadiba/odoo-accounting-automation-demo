"""IFRS 15 deferral of subscription sales (pure functions, no Odoo).

An order paid upfront is a contract liability, released to revenue by day over the service
period. Amounts stay at the USD value of the payment date (non-monetary item, IAS 21.23):
the liability is never revalued. A refund lowers the transaction price: the part already
recognised is reversed (revenue_reversal), the rest leaves the liability (refund_from_liability).
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path


def add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    last = [31, 29 if y % 4 == 0 else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return date(y, m, min(d.day, last))


@dataclass
class Order:
    order_id: str
    paid_on: date
    months: int
    amount_usd: float
    refund_on: date | None = None
    refund_usd: float = 0.0
    kind: str = ""          # '', 'refund_full', 'refund_prorata', 'chargeback'

    @property
    def start(self) -> date:
        return self.paid_on

    @property
    def end(self) -> date:             # exclusive
        return add_months(self.paid_on, self.months)


def load_orders(path: Path) -> list[Order]:
    out = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            out.append(Order(r["order_id"], date.fromisoformat(r["paid_on"]), int(r["months"]),
                             float(r["amount_usd"]),
                             date.fromisoformat(r["refund_on"]) if r["refund_on"] else None,
                             float(r["refund_usd"] or 0), r["refund_kind"]))
    return out


def recognised_to(o: Order, upto: date) -> float:
    """Cumulative revenue recognised for one order at the END of day `upto` (inclusive)."""
    if upto < o.start:
        return 0.0
    if o.refund_on and o.refund_on <= upto:
        if o.kind in ("refund_full", "chargeback"):
            return 0.0                              # whole price returned: nothing stays earned
        # pro-rata refund of the unused part: the service ends on the refund date and the
        # amount kept is earned in full by then
        return round(o.amount_usd - o.refund_usd, 2)
    total_days = (o.end - o.start).days
    days = min((upto - o.start).days + 1, total_days)
    return o.amount_usd * days / total_days


def liability_at(o: Order, at: date) -> float:
    if o.paid_on > at:
        return 0.0
    refunded = o.refund_usd if (o.refund_on and o.refund_on <= at) else 0.0
    return o.amount_usd - refunded - recognised_to(o, at)


def month_rollforward(orders: list[Order], start: date, end: date) -> dict:
    """Roll-forward of the contract liability for [start, end]; must tie to the cent."""
    prev = start - timedelta(days=1)
    r = dict(opening=0.0, billings=0.0, revenue_recognised=0.0, revenue_reversal=0.0,
             refund_from_liability=0.0, closing=0.0, orders=0)
    for o in orders:
        r["opening"] += liability_at(o, prev)
        r["closing"] += liability_at(o, end)
        if start <= o.paid_on <= end:
            r["billings"] += o.amount_usd
            r["orders"] += 1
        before, after = recognised_to(o, prev), recognised_to(o, end)
        refunded_now = o.refund_on is not None and start <= o.refund_on <= end
        if refunded_now:
            # revenue earned up to the refund, then the reversal of what the refund takes back
            earned_until = recognised_to(Order(o.order_id, o.paid_on, o.months, o.amount_usd),
                                         o.refund_on - timedelta(days=1))
            r["revenue_recognised"] += earned_until - before
            if o.kind in ("refund_full", "chargeback"):
                r["revenue_reversal"] += earned_until
                r["refund_from_liability"] += o.refund_usd - earned_until
            else:   # pro-rata: the kept amount is earned at the refund date, the rest is refunded
                r["revenue_recognised"] += after - earned_until
                r["refund_from_liability"] += o.refund_usd
        else:
            r["revenue_recognised"] += after - before
    raw_tie = (r["opening"] + r["billings"] - (r["revenue_recognised"] - r["revenue_reversal"])
               - (r["refund_from_liability"] + r["revenue_reversal"]) - r["closing"])
    r = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items()}
    # closing is derived from the rounded parts so the published roll-forward adds up to the cent
    r["revenue_net"] = round(r["revenue_recognised"] - r["revenue_reversal"], 2)
    r["refunds_total"] = round(r["refund_from_liability"] + r["revenue_reversal"], 2)
    r["rounding"] = round(r["opening"] + r["billings"] - r["revenue_net"] - r["refunds_total"] - r["closing"], 2)
    r["tie_out_diff"] = round(raw_tie, 2)
    return r
