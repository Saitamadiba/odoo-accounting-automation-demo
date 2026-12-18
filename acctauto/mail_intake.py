"""E-mail intake: invoices and vendor statements arrive by mail, are checked, then handed to AP.

Source: .eml files in data/mail, or an IMAP mailbox (read-only: messages are fetched, never changed or
deleted) when ACCTAUTO_IMAP_HOST / _USER / _PASSWORD are set. Checks, in order:
  1. already processed (Message-ID)
  2. our own mail server's SPF/DKIM verdict: a failed one = forged sender, quarantined
  3. sender's domain looks like a known vendor's but is not it (kesler / kessler), or the display name is a
     known vendor on a foreign domain: quarantined, because that is how payment fraud arrives
  4. attachments: only real PDFs and CSV statements; programs, renamed files and PDFs with scripts are quarantined
  5. no attachment but a link: never opened, a person asks the vendor for the file
An unknown sender with a clean PDF passes: AP's vendor check stops the invoice and asks to onboard the vendor.
Quarantined files are not saved anywhere; the message stays in the mailbox.
"""
from __future__ import annotations

import email
import hashlib
import imaplib
import os
import re
from collections import Counter
from difflib import SequenceMatcher
from email import policy
from email.utils import parseaddr
from pathlib import Path

from .audit import Audit, now
from .config import ENTITIES, INBOX, MAIL, VENDOR_STATEMENTS
from .ledger import Ledger

OUR_MAIL_SERVER = os.environ.get("ACCTAUTO_MAIL_SERVER", "mx.demo-group.example")
MAX_BYTES = 15_000_000
ACTIVE_PDF = re.compile(rb"/(JavaScript|JS|Launch|EmbeddedFile|RichMedia)\b")


def known_senders(L: Ledger) -> dict[str, tuple[str, str]]:
    """domain -> (entity, vendor name), from the vendor master in Odoo."""
    out = {}
    for ent in ENTITIES:
        for p in L.o.search_read("res.partner", [["company_id", "=", L.company(ent)], ["supplier_rank", ">", 0], ["email", "!=", False]],
                                 ["name", "email"], company=L.company(ent)):
            out[p["email"].split("@")[-1].lower()] = (ent, p["name"])
    return out


def _plain(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def check_sender(addr: str, display: str, known: dict) -> tuple[str, str]:
    """('known' | 'unknown' | 'lookalike', explanation)"""
    domain = addr.split("@")[-1].lower()
    if domain in known:
        return "known", known[domain][1]
    stem = _plain(domain.rsplit(".", 1)[0])
    for d, (_, name) in known.items():
        if SequenceMatcher(None, stem, _plain(d.rsplit(".", 1)[0])).ratio() >= 0.85:
            return "lookalike", f"domain {domain} imitates {d} ({name})"
        if _plain(display) == _plain(name):
            return "lookalike", f"uses the name {name} but writes from {domain}, not {d}"
    return "unknown", domain


def sender_forged(msg) -> str:
    """Only the header added by our own server counts: a sender can write any other one."""
    for h in msg.get_all("Authentication-Results", []):
        if str(h).split(";")[0].strip().lower() == OUR_MAIL_SERVER:
            bad = re.findall(r"\b(spf|dkim|dmarc)=(fail|softfail|permerror)", str(h), re.I)
            return ", ".join(f"{a}={b}" for a, b in bad)
    return "no verdict from our mail server"


def check_attachment(name: str, data: bytes) -> str:
    """Empty string = accepted, otherwise the reason it is refused."""
    if len(data) > MAX_BYTES:
        return "larger than 15 MB"
    low = name.lower()
    if low.endswith(".pdf"):
        if not data.startswith(b"%PDF-"):
            return "is named .pdf but is not a PDF"
        if ACTIVE_PDF.search(data):
            return "PDF contains a script, a launch action or an embedded file"
        return ""
    if low.endswith(".csv"):
        return "" if b"\x00" not in data else "is named .csv but is binary"
    return "file type not accepted (only PDF invoices and CSV statements)"


def safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", Path(name.replace("\\", "/")).name).lstrip(".")[:120] or "file"


def fetch_imap(audit: Audit, folder="INBOX") -> int:
    """Copy new messages from the mailbox into data/mail. Read-only: BODY.PEEK leaves them unread."""
    host = os.environ.get("ACCTAUTO_IMAP_HOST")
    if not host:
        return 0
    MAIL.mkdir(parents=True, exist_ok=True)
    n = 0
    with imaplib.IMAP4_SSL(host, timeout=60) as m:
        m.login(os.environ["ACCTAUTO_IMAP_USER"], os.environ["ACCTAUTO_IMAP_PASSWORD"])
        m.select(folder, readonly=True)
        _, ids = m.search(None, "UNSEEN")
        for i in ids[0].split():
            _, d = m.fetch(i, "(BODY.PEEK[])")
            raw = d[0][1]
            f = MAIL / f"imap_{hashlib.sha256(raw).hexdigest()[:20]}.eml"
            if not f.exists():
                f.write_bytes(raw)
                n += 1
    return n


def run(L: Ledger, audit: Audit, run_id: str) -> dict:
    stats = Counter(fetched=fetch_imap(audit))
    known = known_senders(L)
    for d in (INBOX, VENDOR_STATEMENTS):
        d.mkdir(parents=True, exist_ok=True)
    for f in sorted(MAIL.glob("*.eml")):
        raw = f.read_bytes()
        msg = email.message_from_bytes(raw, policy=policy.default)
        mid = str(msg.get("Message-ID") or hashlib.sha256(raw).hexdigest()).strip()
        if audit.db.execute("SELECT 1 FROM mail WHERE message_id=?", (mid,)).fetchone():
            stats["already_processed"] += 1
            continue
        display, addr = parseaddr(str(msg.get("From", "")))
        status, files = one(audit, run_id, mid, msg, display, addr, known)
        audit.db.execute("INSERT INTO mail(message_id,at,sender,subject,status,files) VALUES(?,?,?,?,?,?)",
                         (mid, now(), addr, str(msg.get("Subject", "")), status, ", ".join(files)))
        audit.db.commit()
        stats[status] += 1
    return dict(stats)


def one(audit, run_id, mid, msg, display, addr, known) -> tuple[str, list[str]]:
    verdict, why = check_sender(addr, display, known)
    ent = known[addr.split("@")[-1].lower()][0] if verdict == "known" else "GROUP"
    subject = str(msg.get("Subject", ""))[:80]

    def stop(kind, sev, text):
        audit.exception(run_id, f"mail:{mid}", kind, ent, sev, f"mail from {addr} ('{subject}'): {text}", "nothing was saved or opened; the message stays in the mailbox",
                        source=mid)
        return "quarantined" if sev == "high" else "needs_person", []

    forged = sender_forged(msg)
    if forged:
        return stop("mail_forged_sender", "high", f"sender check failed ({forged}). Do not answer; call the vendor on the number in the master file")
    if verdict == "lookalike":
        return stop("mail_lookalike_sender", "high", f"{why}. Likely payment fraud: do not answer; call the vendor on the number in the master file")
    parts = [(p.get_filename() or "", p.get_payload(decode=True) or b"") for p in msg.iter_attachments()]
    if not parts:
        body = msg.get_body(("plain", "html"))
        if body and re.search(r"https?://", body.get_content()):
            return stop("mail_link_only", "medium", "asks to download the invoice from a link. The link was not opened: ask the vendor for the PDF")
        return "no_invoice", []
    refused = [(n, r) for n, d in parts if (r := check_attachment(n, d))]
    if refused:
        return stop("mail_bad_attachment", "high", "; ".join(f"'{n}' {r}" for n, r in refused))
    saved = []
    for n, d in parts:
        folder = INBOX if n.lower().endswith(".pdf") else VENDOR_STATEMENTS
        if folder is VENDOR_STATEMENTS and verdict != "known":
            return stop("mail_bad_attachment", "high", f"statement '{n}' from an unknown sender")
        target = folder / safe_name(n)
        if target.exists() and target.read_bytes() != d:
            target = folder / f"{hashlib.sha256(d).hexdigest()[:8]}_{safe_name(n)}"
        target.write_bytes(d)
        saved.append(target.name)
    return "accepted", saved
