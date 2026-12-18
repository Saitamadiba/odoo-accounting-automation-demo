"""Optional: let Claude read an invoice that has no text layer (a scan or a photo).

Off by default (scans are read locally). Enable with ACCTAUTO_SCAN=claude and Claude API credentials (`ant auth login`, or
ANTHROPIC_API_KEY). The model only extracts fields into a fixed schema; it never decides
anything. Its output is validated exactly like the deterministic parser's, and the resulting
proposal is labelled as AI-extracted so the approver compares it with the image.
"""
from __future__ import annotations

import base64
from datetime import date
from pathlib import Path

from pydantic import BaseModel, Field

from .extract import InvoiceDoc

MODEL = "claude-opus-5-5"


class Line(BaseModel):
    description: str
    quantity: float
    unit_price: float
    amount: float


class Extracted(BaseModel):
    vendor_name: str
    vendor_vat_id: str = Field(description="VAT ID exactly as printed, empty if none")
    bank_account: str = Field(description="IBAN or bank account exactly as printed")
    bill_to: str
    invoice_number: str
    invoice_date: date
    due_date: date | None
    po_number: str = Field(description="purchase order number if printed, else empty")
    currency: str = Field(description="ISO 4217 code")
    lines: list[Line]
    net_amount: float
    vat_rate_percent: float
    vat_amount: float
    total_amount: float


PROMPT = (
    "Extract the fields of this vendor invoice into the schema. Copy values exactly as printed. "
    "Do not compute or correct anything: if the printed total does not equal net + VAT, report "
    "both as printed. If a field is not on the page, leave it empty rather than guessing."
)


def extract_with_claude(pdf: Path) -> InvoiceDoc:
    import anthropic

    client = anthropic.Anthropic()
    data = base64.standard_b64encode(pdf.read_bytes()).decode()
    resp = client.messages.parse(
        model=MODEL,
        max_tokens=4000,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": [
            {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": data}},
            {"type": "text", "text": PROMPT}]}],
        output_format=Extracted,
    )
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        raise ValueError(f"Claude could not extract this invoice (stop_reason={resp.stop_reason})")
    x = resp.parsed_output
    return InvoiceDoc(vendor_name=x.vendor_name, vendor_vat=x.vendor_vat_id, iban=x.bank_account,
                      bill_to=x.bill_to, number=x.invoice_number, invoice_date=x.invoice_date,
                      due_date=x.due_date, po=x.po_number, currency=x.currency.upper(),
                      lines=[(l.description, l.quantity, l.unit_price, l.amount) for l in x.lines],
                      net=x.net_amount, vat_rate=x.vat_rate_percent, vat=x.vat_amount,
                      total=x.total_amount, extractor=f"claude:{MODEL}")
