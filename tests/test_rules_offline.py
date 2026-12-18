"""No Odoo, no network: frameworks, VAT by date, mail checks, local scan checks, rule watcher."""
import json
from datetime import date
from email.message import EmailMessage

import httpx
import pytest

from acctauto import frameworks as fw
from acctauto import local_scan, mail_intake, rulewatch, vat
from acctauto.config import RULES

NOV30 = date(2026, 11, 30)
TOPICS = {"revenue", "receivables", "fixed_assets", "fx", "consolidation"}


def test_every_framework_is_complete_and_calculates():
    items = [{"net": 1000.0, "days_overdue": d, "domestic": d < 50} for d in (0, 20, 45, 75, 120)]
    for key, f in fw.load().items():
        assert set(f["rules"]) == TOPICS and all(r["ref"] and r["text"] and r["check"] for r in f["rules"].values()), key
        assert 0 < fw.allowance(fw.params("receivables", key), items) < 5000
        assert 0 < fw.accumulated(fw.params("fixed_assets", key), 14400, "it", date(2026, 9, 1), NOV30) < 14400


def test_allowance_by_hand():
    items = [{"net": 1000.0, "days_overdue": 0, "domestic": True}, {"net": 1000.0, "days_overdue": 120, "domestic": False}]
    a = lambda k: fw.allowance(fw.params("receivables", k), items)
    assert a("ifrs") == 505.00              # 0.5 % + 50 %
    assert a("swiss_co") == 150.00          # 5 % domestic + 10 % foreign
    assert a("hgb") == 510.00 and a("pcg") == 500.00 and a("frs102") == 500.00


def test_depreciation_by_hand():
    d = lambda k, cost=12000.0: fw.accumulated(fw.params("fixed_assets", k), cost, "it", date(2026, 9, 1), NOV30)
    assert d("ifrs") == 1000.00             # 3 of 36 months
    assert d("swiss_co") == 1200.00         # 40 % a year on book value, 3 months
    assert d("jgaap") == 1500.00            # 2 / 4 years, 3 months
    assert d("hgb", 850.0) < 850 and d("ifrs", 850.0) == 850.0      # the low-value limit differs
    p = fw.params("fixed_assets", "swiss_co")
    assert fw.accumulated(p, 10000, "it", date(2025, 1, 1), date(2026, 12, 31)) == 6400.00     # 4,000 then 2,400


def test_unrealised_gains_stay_out_of_profit_where_the_rule_says_so():
    for key, kept in (("ifrs", 100), ("hgb", 100), ("swiss_co", 0), ("pcg", 0)):
        p = fw.params("fx", key)
        assert fw.fx_in_profit(p, 100) == kept and fw.fx_in_profit(p, -100) == -100


def test_vat_depends_on_the_invoice_date():
    ok = lambda c, d, r: r in vat.allowed(c, c, date.fromisoformat(d))[0]
    assert ok("CH", "2023-12-31", 7.7) and not ok("CH", "2024-01-01", 7.7) and ok("CH", "2024-01-01", 8.1)
    assert ok("DE", "2020-08-15", 16) and not ok("DE", "2026-11-20", 16)
    assert vat.allowed("DE", "GB", NOV30)[0] == {0.0}
    with pytest.raises(KeyError):
        vat.allowed("CH", "CH", date(2010, 1, 1))


def test_vat_table_has_no_gaps_or_overlaps():
    for code, c in vat.table().items():
        for a, b in zip(c["periods"], c["periods"][1:]):
            assert (date.fromisoformat(b["from"]) - date.fromisoformat(a["to"])).days == 1, code
        assert c["periods"][-1]["to"] is None


KNOWN = {"kessler-buero.example": ("GMBH", "Kessler Bürobedarf GmbH")}


@pytest.mark.parametrize("addr,name,want", [("x@kessler-buero.example", "Kessler", "known"), ("x@kesler-buero.example", "Any", "lookalike"),
                                            ("x@mail.example", "Kessler Bürobedarf GmbH", "lookalike"), ("x@nordlicht-events.example", "Nordlicht", "unknown")])
def test_sender(addr, name, want):
    assert mail_intake.check_sender(addr, name, KNOWN)[0] == want


def test_only_our_own_mail_server_can_vouch():
    m = EmailMessage()
    m["Authentication-Results"] = "mx.attacker.example; spf=pass; dkim=pass"
    assert mail_intake.sender_forged(m)
    m["Authentication-Results"] = "mx.demo-group.example; spf=pass; dkim=pass"
    assert not mail_intake.sender_forged(m)


def test_attachments():
    ok = mail_intake.check_attachment
    assert not ok("a.pdf", b"%PDF-1.4 x") and not ok("s.csv", b"a,b")
    assert ok("a.pdf", b"MZ") and ok("a.pdf", b"%PDF-1.4 /JavaScript (x)") and ok("a.pdf.exe", b"MZ") and ok("a.zip", b"PK")
    assert mail_intake.safe_name("../../etc/passwd.pdf") == "passwd.pdf"


def test_imap_is_read_only(monkeypatch, tmp_path):
    calls = []

    class Box:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def login(self, u, p): calls.append("login")
        def select(self, f, readonly=False): calls.append(("select", readonly))
        def search(self, *a): return "OK", [b"1"]
        def fetch(self, i, what): calls.append(what); return "OK", [(b"", b"From: a@b.example\r\n\r\nhi")]
    monkeypatch.setattr(mail_intake.imaplib, "IMAP4_SSL", Box)
    monkeypatch.setattr(mail_intake, "MAIL", tmp_path)
    for k in ("HOST", "USER", "PASSWORD"):
        monkeypatch.setenv(f"ACCTAUTO_IMAP_{k}", "x")
    assert mail_intake.fetch_imap(None) == 1 and mail_intake.fetch_imap(None) == 0      # the same mail is stored once
    assert ("select", True) in calls and "(BODY.PEEK[])" in calls


# ---- local scans -------------------------------------------------------------------------------------
PAGE = "Invoice number: CA-77381\nBill to: Demo Group Inc.\nInvoice date: 2026-11-01\nNet 3,400.00\nTotal 3,400.00 USD\nUSt-IdNr.: DE822222222 IBAN: DE36999999990000007720"


def reading(**kw):
    return local_scan.LocalInvoice(**{**dict(vendor_name="C", bill_to="Demo Group Inc.", invoice_number="CA-77381", invoice_date="2026-11-01", due_date="", po_number="",
                                           currency="USD", lines=[], net_amount=3400, vat_rate_percent=0, vat_amount=0, total_amount=3400), **kw})


def test_second_reader_confirms_whole_values_only():
    assert local_scan.unconfirmed(reading(), PAGE) == []
    for wrong in ({"invoice_number": "CA-7738"}, {"total_amount": 400}, {"bill_to": "Other Inc."}, {"invoice_number": ""}):
        assert local_scan.unconfirmed(reading(**wrong), PAGE), wrong
    assert local_scan.on_page("DE822222222", PAGE) and not local_scan.on_page("DE82222222", PAGE)      # a lost digit, seen in testing


def test_misread_iban_is_refused():
    assert local_scan.bank_from_ocr(PAGE).endswith("7720")
    with pytest.raises(local_scan.ScanRefused, match="checksum"):
        local_scan.bank_from_ocr(PAGE.replace("7720", "7780"))


def test_invoices_cannot_be_sent_to_another_machine():
    local_scan.check_loopback("http://127.0.0.1:11434")
    for url in ("https://api.example.com", "http://192.168.1.5:11434", "http://127.0.0.1.evil.example"):
        with pytest.raises(local_scan.ScanRefused):
            local_scan.check_loopback(url)


def test_local_mode_never_touches_the_cloud_client(monkeypatch, tmp_path):
    import sys

    from acctauto import extract
    monkeypatch.delenv("ACCTAUTO_SCAN", raising=False)
    monkeypatch.delenv("ACCTAUTO_LLM", raising=False)
    monkeypatch.setitem(sys.modules, "anthropic", None)            # importing it would fail
    monkeypatch.setattr(extract, "pdf_text", lambda p: "")
    monkeypatch.setattr(local_scan, "extract_local", lambda p: "read here")
    assert extract.extract(tmp_path / "x.pdf") == "read here"


# ---- rule watcher ---------------------------------------------------------------------------------------
TABLE = json.loads((RULES / "vat_rates.json").read_text())["countries"]
TODAY = date(2026, 12, 18)


def eu_page(change=None):
    rows = []
    for code, c in TABLE.items():
        if c["eu"]:
            p = rulewatch.current(c, TODAY)
            std = change.get(code, p["standard"]) if change else p["standard"]
            cells = ["EL" if code == "GR" else code, c["name"], f"{std:g}", " / ".join(f"{x:g}" for x in p["reduced"]), "-", "-"]
            rows.append("<tr>" + "".join(f"<td>{x}</td>" for x in cells) + "</tr>")
    return "<table>" + "".join(rows) + "</table>"


def test_eu_rate_change_is_found_and_nothing_else():
    f = lambda page: rulewatch.eu_findings(rulewatch.parse_eu_table(page), TABLE, "u", TODAY)
    assert f(eu_page()) == []
    got = f(eu_page({"FR": 21}))
    assert len(got) == 1 and got[0][0] == "HIGH" and "France" in got[0][2]
    assert any(x[0] == "MED" for x in f("<p>new layout</p>"))


def test_rate_missing_from_its_official_page():
    ch = TABLE["CH"]
    assert rulewatch.vat_page_findings("Normal rate: 8,1 % reduced 2.6 % special 3,8%", "CH", ch, "u", TODAY) == []
    assert "8.1 %" in rulewatch.vat_page_findings("Normal rate: 8.5 %, 2.6 %, 3.8 %", "CH", ch, "u", TODAY)[0][2]


def test_law_text_news_outage_and_stale_source():
    law = {"id": "x", "name": "Law", "kind": "law_text", "url": "https://x.example", "covers": []}
    st, old = {}, "<p>" + "Monetary items are translated at the closing rate. " * 10 + "</p>"
    assert rulewatch.check(law, st, TABLE, TODAY, lambda u: old) == []
    got = rulewatch.check(law, st, TABLE, TODAY, lambda u: old.replace("closing", "average"))
    assert got[0][0] == "HIGH" and "average" in got[0][2]

    again = rulewatch.check(law, st, TABLE, TODAY, lambda u: old.replace("closing", "average"))
    assert again and again[0][0] == "HIGH"                         # stays open until a person signs it off

    news, st = {**law, "kind": "news_page"}, {}
    link = lambda t, u: f'<a href="{u}">{t}</a>'
    a, b = link("Amendments to the leases standard issued, 3 March 2026", "/1"), link("New standard on revenue published, 17 December 2026", "/2")
    first = rulewatch.check(news, st, TABLE, TODAY, lambda u: a)
    assert [x[0] for x in first] == ["MED", "INFO"] and "2026-03" in first[0][2]          # newest item is nine months old
    assert [x[2] for x in rulewatch.check(news, st, TABLE, TODAY, lambda u: a + b) if x[0] == "INFO"] == ["Law: New standard on revenue published, 17 December 2026"]

    def down(u):
        raise httpx.ConnectTimeout("x")
    assert rulewatch.check(news, st, TABLE, TODAY, down)[0][0] == "MED"


def test_law_change_stays_open_until_a_person_accepts_it(tmp_path):
    class Log:
        rows = []
        def log(self, *a): self.rows.append(a)
    (tmp_path / "memory.json").write_text(json.dumps({"de_hgb256a": {"text": "old", "pending": "new"}}))
    for who in ("acctauto", ""):
        with pytest.raises(PermissionError):
            rulewatch.acknowledge("de_hgb256a", who, Log(), tmp_path)
    rulewatch.acknowledge("de_hgb256a", "Dana Controller", Log(), tmp_path)
    assert json.loads((tmp_path / "memory.json").read_text())["de_hgb256a"] == {"text": "new"} and len(Log.rows) == 1
    with pytest.raises(SystemExit, match="no open law change"):
        rulewatch.acknowledge("de_hgb256a", "Dana Controller", Log(), tmp_path)


def test_exact_copy_under_another_name_is_reported(monkeypatch, tmp_path):
    from acctauto import ap
    (tmp_path / "001_a.pdf").write_bytes(b"same")
    (tmp_path / "002_b.pdf").write_bytes(b"same")
    sha, out = ap.sha256_file(tmp_path / "001_a.pdf"), []
    monkeypatch.setattr(ap, "INBOX", tmp_path)
    x = ap.AP.__new__(ap.AP)
    x.run_id, x.stats = "t", __import__("collections").Counter()
    x.audit = type("A", (), {"proposals": lambda s, **k: [{"source_sha256": sha, "source": "001_a.pdf"}], "resolve_stale": lambda s, *a: 0,
                             "exception": lambda s, *a, **k: out.append(a[2])})()
    assert x.run() == {"already_drafted": 1, "exceptions": 1} and out == ["duplicate"]
