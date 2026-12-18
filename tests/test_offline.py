"""Unit tests that need no Odoo: IFRS 15 maths, invoice parsing, controls, AI-extraction wiring."""
from datetime import date

import pytest

from acctauto.audit import check_approver
from acctauto.extract import parse_text, to_number
from acctauto.revenue import Order, liability_at, month_rollforward, recognised_to

NOV1, NOV30 = date(2026, 11, 1), date(2026, 11, 30)


def test_monthly_plan_straddling_month_end():
    o = Order("a", date(2026, 11, 16), 1, 30.0)          # 16 Nov -> 15 Dec, 30 days
    assert round(recognised_to(o, NOV30), 2) == 15.00     # 15 of 30 days earned in November
    assert round(liability_at(o, NOV30), 2) == 15.00


def test_annual_prepaid_released_by_day():
    o = Order("b", date(2026, 9, 1), 12, 365.0)            # 365 days, 1.00 a day
    assert round(recognised_to(o, NOV30), 2) == 91.00     # Sep 30 + Oct 31 + Nov 30
    rf = month_rollforward([o], NOV1, NOV30)
    assert rf["revenue_net"] == 30.00 and rf["closing"] == 274.00 and rf["tie_out_diff"] == 0


def test_full_refund_reverses_revenue_already_recognised():
    o = Order("c", date(2026, 10, 25), 1, 31.0, refund_on=date(2026, 11, 5), refund_usd=31.0, kind="refund_full")
    rf = month_rollforward([o], NOV1, NOV30)
    # October had recognised 7 days (25-31 Oct); November reverses them and the liability goes to zero
    assert rf["opening"] == 24.00 and rf["closing"] == 0.00
    assert rf["revenue_net"] == -7.00 and rf["refunds_total"] == 31.00 and rf["tie_out_diff"] == 0


def test_prorata_refund_keeps_the_used_part():
    o = Order("d", date(2026, 9, 1), 3, 91.0, refund_on=date(2026, 11, 1), refund_usd=30.0, kind="refund_prorata")
    rf = month_rollforward([o], NOV1, NOV30)          # 61 days used (Sep + Oct), 30 refunded
    assert rf["closing"] == 0.0 and rf["refunds_total"] == 30.0 and rf["revenue_net"] == 0.0 and rf["tie_out_diff"] == 0


def test_rollforward_always_ties_on_random_book():
    import random
    rng = random.Random(7)
    orders = []
    for i in range(3000):
        d = date(2026, 9, 1).toordinal() + rng.randint(0, 90)
        o = Order(str(i), date.fromordinal(d), rng.choice([1, 3, 12]), round(rng.uniform(5, 90), 2))
        if rng.random() < 0.1:
            rd = date.fromordinal(d + rng.randint(1, 25))
            if rd < o.end and rd <= NOV30:
                o.refund_on, o.kind = rd, rng.choice(["refund_full", "chargeback"])
                o.refund_usd = o.amount_usd
        orders.append(o)
    rf = month_rollforward(orders, NOV1, NOV30)
    assert abs(rf["tie_out_diff"]) < 0.01


GERMAN = """Kessler Bürobedarf GmbH
Lindenweg 3
RECHNUNG
Rechnungsempfänger: Demo Group GmbH
Rechnungsnummer: KB-2026-0467
Rechnungsdatum: 06.11.2026
Fällig am: 06.12.2026
Ihre Bestellnummer: PO-GMBH-0011
Währung: EUR
Beschreibung Menge Einzelpreis Betrag
Druckerpapier A4 (Karton) 30 24,90 747,00
Monitor 27 Zoll 4 1.289,00 5.156,00
Nettobetrag: 5.903,00
USt 19 %: 1.121,57
Gesamtbetrag: 7.024,57 EUR
USt-IdNr.: DE822222222    IBAN: DE36999999990000007720
"""


def test_parse_german_invoice_and_number_format():
    d = parse_text(GERMAN)
    assert d.number == "KB-2026-0467" and d.invoice_date == date(2026, 11, 6) and d.po == "PO-GMBH-0011"
    assert d.net == 5903.00 and d.vat_rate == 19.0 and d.vat == 1121.57 and d.total == 7024.57
    assert d.lines[1] == ("Monitor 27 Zoll", 4.0, 1289.00, 5156.00)
    assert d.iban == "DE36999999990000007720" and d.vendor_vat == "DE822222222"


def test_numbers():
    assert to_number("1.234,56", "de") == 1234.56 and to_number("1,234.56", "en") == 1234.56


def test_empty_text_is_refused_not_guessed():
    with pytest.raises(ValueError):
        parse_text("   ")


def test_preparer_cannot_approve():
    with pytest.raises(PermissionError):
        check_approver("acctauto")
    with pytest.raises(PermissionError):
        check_approver(" ")
    check_approver("Dana Controller")


def test_ai_extraction_is_wired_to_structured_output(monkeypatch, tmp_path):
    """No network: a fake client stands in for the Claude API and we check what is sent and returned."""
    import anthropic

    from acctauto import llm

    seen = {}

    class FakeMessages:
        def parse(self, **kw):
            seen.update(kw)
            x = llm.Extracted(vendor_name="Crescent Analytics Inc.", vendor_vat_id="", bank_account="ACH 000000002-88017",
                              bill_to="Demo Group Inc.", invoice_number="CA-77381", invoice_date=date(2026, 11, 1), due_date=None,
                              po_number="PO-INC-0007", currency="usd",
                              lines=[llm.Line(description="Analytics platform - monthly", quantity=1, unit_price=3200, amount=3200)],
                              net_amount=3200, vat_rate_percent=0, vat_amount=0, total_amount=3200)
            return type("R", (), {"stop_reason": "end_turn", "parsed_output": x})()

    monkeypatch.setattr(anthropic, "Anthropic", lambda: type("C", (), {"messages": FakeMessages()})())
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    doc = llm.extract_with_claude(pdf)
    assert seen["model"] == "claude-opus-5-5" and seen["output_format"] is llm.Extracted
    assert seen["messages"][0]["content"][0]["type"] == "document"
    assert doc.currency == "USD" and doc.total == 3200 and doc.extractor.startswith("claude:")
