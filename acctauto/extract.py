"""Invoice capture: PDF -> fields.

Two extractors produce the same `InvoiceDoc`:
  * `parse_text`: deterministic, for PDFs with a text layer (German and English layouts, both
    number formats). No AI: same input, same output.
  * `llm.extract_with_claude`: optional, for scans without a text layer (ACCTAUTO_LLM=1). Claude
    reads the page; its output goes through exactly the same validation as the parser's, and the
    proposal is labelled "AI-extracted: compare with the image".
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from pypdf import PdfReader


@dataclass
class InvoiceDoc:
    vendor_name: str = ""
    vendor_vat: str = ""
    iban: str = ""
    bill_to: str = ""
    number: str = ""
    invoice_date: date | None = None
    due_date: date | None = None
    po: str = ""
    currency: str = ""
    lines: list[tuple[str, float, float, float]] = field(default_factory=list)  # desc, qty, unit, amount
    net: float | None = None
    vat_rate: float | None = None
    vat: float | None = None
    total: float | None = None
    note: str = ""
    extractor: str = "parser"


LABELS = {
    "number": ["Rechnungsnummer", "Invoice number"],
    "date": ["Rechnungsdatum", "Invoice date"],
    "due": ["Fällig am", "Due date"],
    "po": ["Ihre Bestellnummer", "Your PO number"],
    "currency": ["Währung", "Currency"],
    "bill_to": ["Rechnungsempfänger", "Bill to"],
    "net": ["Nettobetrag", "Net amount"],
    "total": ["Gesamtbetrag", "Total due"],
    "vat_id": ["USt-IdNr.", "VAT ID"],
}
NUM = r"-?\d{1,3}(?:[.,\u202f ]\d{3})*(?:[.,]\d{2})|-?\d+(?:[.,]\d{2})"


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def to_number(s: str, locale: str) -> float:
    s = s.strip().replace("\u202f", "").replace(" ", "")
    if locale == "de":
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", "")
    return float(s)


def to_date(s: str) -> date:
    s = s.strip()
    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"unknown date format: {s!r}")


def pdf_text(p: Path) -> str:
    return "\n".join((pg.extract_text() or "") for pg in PdfReader(str(p)).pages)


def labelled(text: str, key: str) -> str:
    for lab in LABELS[key]:
        m = re.search(re.escape(lab) + r"\s*:\s*(.+)", text)
        if m:
            return m.group(1).strip()
    return ""


def parse_text(text: str) -> InvoiceDoc:
    if not text.strip():
        raise ValueError("no text layer")
    locale = "de" if "Rechnung" in text else "en"
    d = InvoiceDoc()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    d.vendor_name = lines[0]
    d.number = labelled(text, "number")
    d.invoice_date = to_date(labelled(text, "date"))
    due = labelled(text, "due")
    d.due_date = to_date(due) if due else None
    d.po = labelled(text, "po")
    d.currency = labelled(text, "currency")[:3].upper()
    d.bill_to = labelled(text, "bill_to")
    m = re.search(r"(?:USt-IdNr\.|VAT ID)\s*:\s*(\S+)\s+IBAN\s*:\s*(.+)", text)
    if m:
        d.vendor_vat = "" if m.group(1) == "-" else m.group(1)
        d.iban = m.group(2).strip()
    net = re.search(r"(?:Nettobetrag|Net amount)\s*:\s*(" + NUM + ")", text)
    vat = re.search(r"(?:USt|VAT)\s+([\d.,]+)\s*%\s*:\s*(" + NUM + ")", text)
    tot = re.search(r"(?:Gesamtbetrag|Total due)\s*:\s*(" + NUM + ")", text)
    d.net = to_number(net.group(1), locale) if net else None
    if vat:
        d.vat_rate = float(vat.group(1).replace(",", "."))
        d.vat = to_number(vat.group(2), locale)
    d.total = to_number(tot.group(1), locale) if tot else None
    row = re.compile(r"^(.*?)\s+(\d+(?:[.,]\d+)?)\s+(" + NUM + r")\s+(" + NUM + r")$")
    in_table = False
    for ln in lines:
        if ln.startswith(("Beschreibung", "Description")):
            in_table = True
            continue
        if ln.startswith(("Nettobetrag", "Net amount")):
            break
        if in_table:
            m = row.match(ln)
            if m:
                d.lines.append((m.group(1), float(m.group(2).replace(",", ".")),
                                to_number(m.group(3), locale), to_number(m.group(4), locale)))
    for ln in lines:
        if "neue Bankverbindung" in ln or "new bank details" in ln.lower():
            d.note = ln
    return d


def extract(p: Path, allow_llm: bool = False) -> InvoiceDoc:
    text = pdf_text(p)
    if text.strip():
        return parse_text(text)
    if allow_llm:
        from .llm import extract_with_claude
        return extract_with_claude(p)
    raise ValueError("no text layer (scanned image): needs manual entry, or set ACCTAUTO_LLM=1 to let Claude read it")
