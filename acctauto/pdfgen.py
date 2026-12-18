"""Render synthetic vendor invoices as PDF (German or English layout, or an image-only 'scan')."""
from __future__ import annotations

import io
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

LABELS = {
    "de": dict(title="RECHNUNG", number="Rechnungsnummer", date="Rechnungsdatum", due="Fällig am",
               po="Ihre Bestellnummer", vat_id="USt-IdNr.", iban="IBAN", bill_to="Rechnungsempfänger",
               desc="Beschreibung", qty="Menge", unit="Einzelpreis", amount="Betrag", net="Nettobetrag",
               vat="USt", total="Gesamtbetrag", currency="Währung"),
    "en": dict(title="INVOICE", number="Invoice number", date="Invoice date", due="Due date",
               po="Your PO number", vat_id="VAT ID", iban="IBAN", bill_to="Bill to",
               desc="Description", qty="Qty", unit="Unit price", amount="Amount", net="Net amount",
               vat="VAT", total="Total due", currency="Currency"),
}


def money(x: float, locale: str) -> str:
    s = f"{x:,.2f}"
    if locale == "de":
        s = s.replace(",", "_").replace(".", ",").replace("_", ".")
    return s


def qty_str(q: float, locale: str) -> str:
    s = f"{q:g}"
    return s.replace(".", ",") if locale == "de" else s


def draw(c: canvas.Canvas, inv: dict):
    L, loc = LABELS[inv["locale"]], inv["locale"]
    v = inv["vendor"]
    y = 800
    c.setFont("Helvetica-Bold", 14)
    c.drawString(50, y, v["name"])
    c.setFont("Helvetica", 9)
    for line in v["address"]:
        y -= 12
        c.drawString(50, y, line)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(400, 800, L["title"])
    c.setFont("Helvetica", 10)
    y = 720
    c.drawString(50, y, f"{L['bill_to']}: {inv['bill_to']}")
    rows = [(L["number"], inv["number"]), (L["date"], inv["date_str"]), (L["due"], inv["due_str"])]
    if inv.get("po"):
        rows.append((L["po"], inv["po"]))
    rows.append((L["currency"], inv["currency"]))
    for k, val in rows:
        y -= 14
        c.drawString(50, y, f"{k}: {val}")
    y -= 30
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, L["desc"]); c.drawString(330, y, L["qty"])
    c.drawString(390, y, L["unit"]); c.drawString(480, y, L["amount"])
    c.setFont("Helvetica", 10)
    for desc, q, unit in inv["lines"]:
        y -= 14
        c.drawString(50, y, desc); c.drawString(330, y, qty_str(q, loc))
        c.drawString(390, y, money(unit, loc)); c.drawString(480, y, money(round(q * unit, 2), loc))
    y -= 26
    c.drawString(330, y, f"{L['net']}: {money(inv['stated_net'], loc)}")
    y -= 14
    rate = f"{inv['vat_rate']:g}".replace(".", ",") if loc == "de" else f"{inv['vat_rate']:g}"
    c.drawString(330, y, f"{L['vat']} {rate} %: {money(inv['stated_vat'], loc)}")
    y -= 14
    c.setFont("Helvetica-Bold", 10)
    c.drawString(330, y, f"{L['total']}: {money(inv['stated_total'], loc)} {inv['currency']}")
    c.setFont("Helvetica", 9)
    y = 120
    if inv.get("note"):
        c.drawString(50, y + 20, inv["note"])
    c.drawString(50, y, f"{L['vat_id']}: {v.get('vat') or '-'}    {L['iban']}: {inv['iban']}")


def write_invoice(path: Path, inv: dict, scanned: bool | str = False):
    """scanned: False = normal PDF; True = a decent office scan; 'bad' = a blurred, tilted low-resolution one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if not scanned:
        c = canvas.Canvas(str(path), pagesize=A4, invariant=1)
        c.setTitle(f"Invoice {inv['number']}")
        draw(c, inv)
        c.showPage()
        c.save()
        return
    # An image-only PDF: the page is a picture, there is no text layer to extract.
    from pypdf import PdfReader
    from PIL import Image  # reportlab depends on Pillow
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, invariant=1)
    draw(c, inv)
    c.showPage(); c.save()
    img = _scan(buf.getvalue(), bad=scanned == "bad")
    c = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    c.setTitle("scan")
    c.drawImage(ImageReader(img), 0, 0, width=A4[0], height=A4[1])
    c.showPage(); c.save()
    assert not PdfReader(str(path)).pages[0].extract_text().strip()
    del Image


def _scan(pdf_bytes: bytes, bad: bool):
    """Turn the page into a picture, the way an office scanner does (pdftoppm, part of poppler)."""
    import subprocess
    import tempfile

    from PIL import Image, ImageFilter
    with tempfile.TemporaryDirectory() as t:
        src = Path(t) / "page.pdf"
        src.write_bytes(pdf_bytes)
        subprocess.run(["pdftoppm", "-r", "200", "-gray", "-png", "-singlefile", str(src), str(Path(t) / "page")],
                       capture_output=True, check=True, timeout=60)
        img = Image.open(Path(t) / "page.png").convert("L")
    w, h = img.size
    if bad:
        return img.resize((w // 5, h // 5)).filter(ImageFilter.GaussianBlur(0.8)).resize((w, h)).rotate(2.2, fillcolor=225)
    return img.filter(ImageFilter.GaussianBlur(0.6)).rotate(0.3, fillcolor=250)
