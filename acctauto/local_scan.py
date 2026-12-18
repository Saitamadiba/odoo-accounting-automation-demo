"""Read scanned invoices on this machine only: nothing leaves it (for privacy-first companies).

Two independent local readers, because each one makes mistakes the other does not:
  reader   a vision model served by Ollama on 127.0.0.1 fills a fixed schema
  witness  Tesseract OCR reads the same page as plain text
Every key value the model returns (invoice number, dates, PO, net, total, bill-to) must also be found
in the OCR text. One value the witness cannot confirm = the invoice goes to a person, with the reason.
The bank account and the VAT ID are taken from the OCR, never from the model: vision models drop digits
in long runs (seen in testing). An IBAN must pass its checksum, and AP then requires it to equal the vendor
master exactly, so a misread causes a hold, never a payment to a wrong account. The result then passes the same AP controls as any other invoice.

The Ollama address must be a loopback address: a remote host is refused, so a wrong setting cannot
send invoices off the machine.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import asdict
from pathlib import Path
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, Field

from .config import OUT
from .extract import InvoiceDoc, sha256_file, to_date

MODEL = os.environ.get("ACCTAUTO_LOCAL_MODEL", "qwen2.5vl:7b")
URL = os.environ.get("ACCTAUTO_OLLAMA_URL", "http://127.0.0.1:11434")
DPI = 200


class Line(BaseModel):
    description: str
    quantity: float
    unit_price: float
    amount: float


class LocalInvoice(BaseModel):
    vendor_name: str = Field(description="company that issued the invoice, first line of the page")
    bill_to: str = Field(description="value after 'Bill to:' or 'Rechnungsempfänger:'")
    invoice_number: str
    invoice_date: str
    due_date: str
    po_number: str = Field(description="value after the PO / Bestellnummer label, empty if none")
    currency: str = Field(description="three-letter code")
    lines: list[Line]
    net_amount: float
    vat_rate_percent: float
    vat_amount: float
    total_amount: float


PROMPT = ("Read this vendor invoice and fill the schema. Copy every value exactly as printed, including dashes. "
          "Do not compute or correct anything. "
          "Leave a field empty when it is not printed.")


class ScanRefused(ValueError):
    """The scan could not be read safely: a person must look at it."""


class ReadersDisagree(ScanRefused):
    """Final for this file: reading it again gives the same answer."""


def check_loopback(url: str) -> str:
    host = urlparse(url).hostname or ""
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ScanRefused(f"local scan reading refuses a non-local model server ({host}): invoices must not leave this machine")
    return url


def render(pdf: Path, folder: Path) -> list[Path]:
    subprocess.run(["pdftoppm", "-r", str(DPI), "-png", "-l", "4", str(pdf), str(folder / "p")], check=True, capture_output=True, timeout=60)
    return sorted(folder.glob("p*.png"))


def ocr(page: Path) -> str:
    return subprocess.run(["tesseract", str(page), "-", "--psm", "6"], check=True, capture_output=True, timeout=120).stdout.decode()


def ask_model(page: Path) -> LocalInvoice:
    # trust_env=False: a proxy setting must not carry the page off the machine either
    with httpx.Client(timeout=600, trust_env=False) as c:
        r = c.post(check_loopback(URL) + "/api/chat", json={
            "model": MODEL, "stream": False, "format": LocalInvoice.model_json_schema(),
            "options": {"temperature": 0, "num_ctx": 8192},
            "messages": [{"role": "user", "content": PROMPT, "images": [base64.b64encode(page.read_bytes()).decode()]}]})
    if r.status_code != 200:
        raise ScanRefused(f"local model not available ({r.status_code}): {r.text[:120]}")
    return LocalInvoice.model_validate_json(r.json()["message"]["content"])


def squash(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def on_page(value: str, text: str) -> bool:
    """The whole value is printed on the page, ignoring case, spaces and punctuation inside it.

    Whole value, not a fragment: 'DE82222222' must not be "confirmed" by 'DE822222222', nor 400.00 by 3,400.00.
    """
    chars = re.sub(r"[\W_]", "", value)
    if not chars:
        return False
    pat = r"[\W_]{0,3}".join(re.escape(c) for c in chars)
    return re.search(r"(?<![^\W_])(?<!\d[.,])" + pat + r"(?![^\W_])(?![.,]\d)", text, re.I) is not None


def iban_ok(s: str) -> bool:
    s = squash(s)
    return int("".join(str(int(ch, 36)) for ch in s[4:] + s[:4])) % 97 == 1


def bank_from_ocr(text: str) -> str:
    m = re.search(r"IBAN\s*[:.;]\s*(.+)", text)
    if not m:
        raise ScanRefused("no text layer; bank account not readable on the scan")
    acc = m.group(1).strip()
    if re.match(r"[A-Z]{2}\d{2}", squash(acc)) and not iban_ok(acc):
        raise ScanRefused(f"no text layer; IBAN read as '{acc}' fails its checksum: misread or wrong, check the page")
    return acc


def vat_id_from_ocr(text: str) -> str:
    m = re.search(r"(?:VAT\s*ID|USt-?\s*IdNr)\s*[.:;]*\s*([A-Z]{2}[A-Z0-9]{8,12})\b", text)
    return m.group(1) if m else ""


def unconfirmed(x: LocalInvoice, text: str) -> list[str]:
    """Key values the OCR text does not contain. Empty list = both readers agree."""
    bad = []
    for label, value in (("invoice number", x.invoice_number), ("invoice date", x.invoice_date), ("bill-to", x.bill_to),
                         ("PO number", x.po_number)):
        if not squash(value):
            if label != "PO number":
                bad.append(f"{label}: not found by the model")
        elif not on_page(value, text):
            bad.append(f"{label}: model read '{value}', OCR does not confirm it")
    if re.search(r"(?i)PO number|Bestellnummer", text) and not squash(x.po_number):
        bad.append("PO number: printed on the page but not read by the model")
    for label, v in (("net", x.net_amount), ("total", x.total_amount)):
        if not on_page(f"{v:.2f}", text):
            bad.append(f"{label}: model read {v:,.2f}, OCR does not confirm it")
    return bad


def extract_local(pdf: Path) -> InvoiceDoc:
    """Each scan is read once; the reading (or the refusal) is kept in out/scan_cache by file hash."""
    cache = OUT / "scan_cache" / f"{sha256_file(pdf)}_{squash(MODEL)}.json"
    if cache.exists():
        d = json.loads(cache.read_text())
        if "refused" in d:
            raise ScanRefused(d["refused"])
        d["invoice_date"], d["due_date"] = to_date(d["invoice_date"]), to_date(d["due_date"]) if d["due_date"] else None
        d["lines"] = [tuple(x) for x in d["lines"]]
        return InvoiceDoc(**d)
    cache.parent.mkdir(parents=True, exist_ok=True)
    try:
        doc = read_scan(pdf)
    except ReadersDisagree as e:
        cache.write_text(json.dumps({"refused": str(e)}))
        raise
    cache.write_text(json.dumps(asdict(doc), default=str))
    return doc


def read_scan(pdf: Path) -> InvoiceDoc:
    for tool in ("pdftoppm", "tesseract"):
        if not shutil.which(tool):
            raise ScanRefused(f"no text layer (scanned image) and {tool} is not installed: needs manual entry")
    with tempfile.TemporaryDirectory() as t:
        pages = render(pdf, Path(t))
        if len(pages) != 1:
            raise ScanRefused(f"no text layer: scan with {len(pages)} pages, local reading supports one page: needs manual entry")
        text = ocr(pages[0])
        try:
            x = ask_model(pages[0])
        except httpx.HTTPError as e:
            raise ScanRefused(f"no text layer (scanned image) and the local model is not running ({type(e).__name__}): needs manual entry") from e
    bad = unconfirmed(x, text)
    if bad:
        raise ReadersDisagree("no text layer; the two local readers disagree: " + "; ".join(bad))
    return InvoiceDoc(vendor_name=x.vendor_name, vendor_vat=vat_id_from_ocr(text), iban=bank_from_ocr(text), bill_to=x.bill_to,
                      number=x.invoice_number, invoice_date=to_date(x.invoice_date), due_date=to_date(x.due_date) if x.due_date.strip() else None,
                      po=x.po_number, currency=x.currency.upper()[:3],
                      lines=[(ln.description, ln.quantity, ln.unit_price, ln.amount) for ln in x.lines],
                      net=x.net_amount, vat_rate=x.vat_rate_percent, vat=x.vat_amount, total=x.total_amount,
                      extractor=f"local:{MODEL}+tesseract")
