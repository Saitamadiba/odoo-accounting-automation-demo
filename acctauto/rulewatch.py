"""Rule watcher: reads official websites and reports what changed. It never changes a rule itself.

  python -m acctauto rules           check every source, write out/rules/digest_DATE.md
For cron: once a day is enough, the sources are public pages.

What it does per kind of source (rules/sources.json):
  eu_vat_table      the EU's table of VAT rates, all 27 states, compared cell by cell with rules/vat_rates.json
  vat_page          an official page that must still show the rates in our table
  law_text          the wording of one section of a law; any change is shown as a diff
  news_page         new headlines since the last run, filtered for accounting and tax words
  sitemap           the site's own list of pages, for sites whose news page is filled in by script
  federal_register  the US government's API for new SEC rules
  manual            sites that refuse automated access: listed as a manual check, never worked around
A source that stops answering, or suddenly has no content, is reported: silence must not look like "no change".
A person updates rules/*.json after reading the source, and signs the file.
"""
from __future__ import annotations

import difflib
import hashlib
import html
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone

import httpx

from .audit import Audit
from .config import OUT, RULES

UA = {"User-Agent": "Mozilla/5.0 (compatible; rulewatch-demo/1.0)", "Accept-Language": "en,de;q=0.8,fr;q=0.7"}
WORDS = re.compile(r"standard|amend|exposure draft|endors|effective|impairment|revenue|lease|consult|IFRS|IAS \d|FRS ?\d|GAAP|FER|\bVAT\b|\bGST\b|tax|"
                   r"rates?\b|taux|TVA|règlement|norme|recommand|Standard|企业会计|准则|增值税|基準|rule", re.I)
SEV = {"HIGH": "high", "MED": "medium", "INFO": "low"}
UPCOMING_DAYS = 400
STALE_MONTHS = 9


def plain(s: str) -> str:
    s = re.sub(r"(?is)<(script|style|noscript|svg|head)\b.*?</\1>", " ", s)
    s = re.sub(r"(?i)</(tr|p|li|h\d|div|td|th)>|<br ?/?>", "\n", s)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    return "\n".join(x for x in (re.sub(r"\s+", " ", ln).strip() for ln in s.splitlines()) if x)


# ---- pure checks, tested offline. A finding is (severity, key, text, url) ---------------------------------
def parse_eu_table(page: str) -> dict[str, tuple[float, list[float]]]:
    out = {}
    for row in re.findall(r"(?is)<tr.*?</tr>", page):
        c = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", x))).strip() for x in re.findall(r"(?is)<t[dh].*?</t[dh]>", row)]
        if len(c) == 6 and re.fullmatch(r"[A-Z]{2}", c[0]) and re.fullmatch(r"\d+(\.\d+)?", c[2]):
            red = sorted({float(x) for cell in c[3:] for x in re.findall(r"\d+(?:\.\d+)?", cell)})
            out["GR" if c[0] == "EL" else c[0]] = (float(c[2]), red)
    return out


def current(country: dict, today: date) -> dict:
    return next(p for p in country["periods"] if (p["from"] or "0000") <= today.isoformat() <= (p["to"] or "9999"))


def eu_findings(official: dict, ours: dict, url: str, today: date) -> list[tuple]:
    out = []
    members = {k for k, v in ours.items() if v["eu"]}
    if len(official) < 27:
        out.append(("MED", "eu:blind", f"EU VAT table: only {len(official)} of 27 countries could be read. The page changed: check by hand", url))
    for code in sorted(members & set(official)):
        p = current(ours[code], today)
        std, red = official[code]
        if (std, red) != (float(p["standard"]), sorted(float(x) for x in p["reduced"])):
            out.append(("HIGH", f"eu:{code}:{std}:{red}", f"{ours[code]['name']}: official VAT rates {std:g} % and {', '.join(f'{x:g}' for x in red)} %, our table has "
                        f"{p['standard']:g} % and {', '.join(f'{x:g}' for x in p['reduced'])} %", url))
    return out


def vat_page_findings(text: str, code: str, country: dict, url: str, today: date) -> list[tuple]:
    p, missing = current(country, today), []
    for r in [p["standard"], *p["reduced"]]:
        n = f"{float(r):g}".replace(".", "[.,]")
        if r and not re.search(rf"(?<![\d.,]){n}\s*(%|per ?cent)", text):
            missing.append(f"{float(r):g} %")
    return [("HIGH", f"vat:{code}:{missing}", f"{country['name']}: the official page no longer shows {', '.join(missing)}. A rate change or a new page layout: check it", url)] if missing else []


def headlines(page: str, base: str) -> list[tuple[str, str]]:
    out, seen = [], set()
    for href, inner in re.findall(r'(?is)<a\b[^>]*?href="([^"#]+)"[^>]*>(.*?)</a>', page):
        t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", inner))).strip()
        long_enough = len(t) >= 30 or (len(t) >= 10 and re.search(r"[\u3040-\u9fff]", t))
        if long_enough and WORDS.search(t) and t not in seen:
            seen.add(t)
            url = str(httpx.URL(base).join(html.unescape(href.strip())))
            if url.startswith("https://") or url.startswith("http://"):
                out.append((t[:220], url))
    return out


MONTHS = {m: i for i, ms in enumerate((("january", "januar", "janvier"), ("february", "februar", "février"), ("march", "märz", "mars"), ("april", "avril"), ("may", "mai"),
                                       ("june", "juni", "juin"), ("july", "juli", "juillet"), ("august", "août"), ("september", "septembre"),
                                       ("october", "oktober", "octobre"), ("november", "novembre"), ("december", "dezember", "décembre")), 1) for m in ms}


def newest(items: list[tuple[str, str]], today: date) -> str:
    """Latest 'YYYY-MM' in the headlines or addresses, '' if none. Future dates (events) do not count as fresh news."""
    best, now_ = "", f"{today:%Y-%m}"
    for t, u in items:
        s = f"{t} {u}".lower()
        for y, m in re.findall(r"(20\d\d)[./\-]?(0[1-9]|1[0-2])(?!\d{3})", s):
            best = max(best, f"{y}-{m}") if f"{y}-{m}" <= now_ else best
        for m, y in re.findall(r"([a-zäéûô]+)\.? (20\d\d)", s):
            if m in MONTHS and f"{y}-{MONTHS[m]:02d}" <= now_:
                best = max(best, f"{y}-{MONTHS[m]:02d}")
    return best


def sitemap_items(page: str, match: str) -> list[tuple[str, str]]:
    urls = [u for u in re.findall(r"<loc>\s*(.*?)\s*</loc>", page) if re.search(match, u)]
    key = lambda u: re.search(r"/(20\d\d)/(\d\d)?", u).group(0)
    return [(f"{key(u).strip('/').replace('/', '-')}: {u.rstrip('/').rsplit('/', 1)[-1].replace('-', ' ')}", html.unescape(u)) for u in sorted(urls, key=key, reverse=True)]


def upcoming(frameworks: dict, today: date) -> list[tuple]:
    out = []
    for f in frameworks.values():
        for u in f["upcoming"]:
            days = (date.fromisoformat(u["effective"]) - today).days
            if 0 <= days <= UPCOMING_DAYS:
                out.append(("INFO", f"soon:{f['name']}:{u['title'][:40]}", f"{f['name']}, in force from {u['effective']} ({days} days): {u['title']}", u["source"]))
    return out


# ---- run ---------------------------------------------------------------------------------------------------
def fetch(url: str) -> str:
    with httpx.Client(headers=UA, timeout=40, follow_redirects=True) as c:
        r = c.get(url)
    r.raise_for_status()
    return r.text


def check(src: dict, st: dict, vat: dict, today: date, get=fetch) -> list[tuple]:
    """Findings of one source; `st` is this source's memory and is updated."""
    url, kind = src["url"], src["kind"]
    if kind == "manual":
        return [("INFO", f"manual:{src['id']}:{today:%Y-%m}", f"{src['name']}: check by hand this month ({src['why']})", url)]
    try:
        page = get(url)
    except httpx.HTTPError as e:
        code = getattr(getattr(e, "response", None), "status_code", type(e).__name__)
        return [("MED", f"down:{src['id']}:{today}", f"{src['name']}: not readable ({code}). No news from it does not mean no change", url)]
    if kind == "eu_vat_table":
        return eu_findings(parse_eu_table(page), vat, url, today)
    if kind == "vat_page":
        return vat_page_findings(plain(json.loads(page)["details"]["body"]) if "/api/content/" in url else plain(page), src["country"], vat[src["country"]], url, today)
    if kind == "law_text":
        text, old = plain(page), st.get("text")
        if len(text) < 200:
            return [("MED", f"blind:{src['id']}", f"{src['name']}: the page has almost no text. Check by hand", url)]
        if not old or old == text:
            st["text"] = text
            st.pop("pending", None)
        else:                                             # the old text stays the baseline until a person signs the change off (acknowledge)
            st["pending"] = text
            d = [x for x in difflib.unified_diff(old.splitlines(), text.splitlines(), lineterm="", n=0) if x[:1] in "+-" and x[:3] not in ("+++", "---")]
            return [("HIGH", f"law:{src['id']}:{hashlib.sha256(text.encode()).hexdigest()[:12]}", f"{src['name']}: the wording changed (accept with: rules --ack " + src['id'] + "): " + " / ".join(x[:200] for x in d[:4]), url)]
        return []
    if kind == "federal_register":
        items = [(f"{r['publication_date']}: {r['title']}", r["html_url"]) for r in json.loads(page)["results"]]
    elif kind == "sitemap":
        items = sitemap_items(page, src["match"])
    else:
        items = headlines(page, url)
    if not items:
        return [("MED", f"blind:{src['id']}", f"{src['name']}: no headline found, the page layout probably changed. Check by hand", url)]
    out, last = [], newest(items, today)
    if last and (today.year - int(last[:4])) * 12 + today.month - int(last[5:]) >= STALE_MONTHS:
        out.append(("MED", f"stale:{src['id']}", f"{src['name']}: the newest item is from {last}. The page may have moved: check by hand", url))
    first, known = "seen" not in st, set(st.get("seen", []))
    new = [i for i in items if i[0] not in known]
    st["seen"] = [i[0] for i in items][:8000]
    if first:                                             # the first run only learns what is already there
        return out + [("INFO", f"base:{src['id']}", f"{src['name']}: first run, {len(items)} headlines stored" + (f", newest {last}" if last else ", none dated: a stale page would not be noticed"), url)]
    return out + [("INFO", f"news:{src['id']}:{hashlib.sha256(t.encode()).hexdigest()[:12]}", f"{src['name']}: {t}", u) for t, u in new[:15]] + (
        [("INFO", f"more:{src['id']}", f"{src['name']}: {len(new) - 15} more new items, open the page", url)] if len(new) > 15 else [])


def acknowledge(source_id: str, by: str, audit: Audit, folder=None) -> str:
    """A named person has read a changed law text: it becomes the new baseline."""
    from .audit import check_approver
    check_approver(by)
    mem = (folder or OUT / "rules") / "memory.json"
    state = json.loads(mem.read_text()) if mem.exists() else {}
    st = state.get(source_id, {})
    if "pending" not in st:
        raise SystemExit(f"no open law change for '{source_id}'. Open: {', '.join(k for k, v in state.items() if 'pending' in v) or 'none'}")
    st["text"] = st.pop("pending")
    mem.write_text(json.dumps(state, ensure_ascii=False))
    audit.log(by, "rule", source_id, "changed law text read and accepted as the new baseline")
    return f"{source_id}: new text accepted by {by}. Update rules/*.json if the rule itself changed."


def run(audit: Audit | None, run_id: str, today: date | None = None, get=fetch, folder=None) -> dict:
    today, folder = today or datetime.now(timezone.utc).date(), folder or OUT / "rules"
    folder.mkdir(parents=True, exist_ok=True)
    mem = folder / "memory.json"
    state = json.loads(mem.read_text()) if mem.exists() else {}
    vat = json.loads((RULES / "vat_rates.json").read_text())["countries"]
    fws = json.loads((RULES / "frameworks.json").read_text())["frameworks"]
    sources = json.loads((RULES / "sources.json").read_text())
    for s in sources:
        state.setdefault(s["id"], {})
    with ThreadPoolExecutor(8) as pool:                   # one request per source, each with its own memory
        res = list(pool.map(lambda s: check(s, state[s["id"]], vat, today, get), sources))
    found = [(*f, s["covers"]) for s, fs in zip(sources, res) for f in fs]
    manual = sum(s["kind"] == "manual" for s in sources)
    read = len(sources) - manual - sum(f[1].startswith("down:") for f in found)
    summary = f"{read} of {len(sources)} official sources read, {manual} to check by hand"
    found += [(*f, []) for f in upcoming(fws, today)]
    found.sort(key=lambda f: ["HIGH", "MED", "INFO"].index(f[0]))
    if audit:
        for sev, key, text, url, _ in found:
            if sev != "INFO":                             # news stays in the digest; only what needs a decision enters the queue
                audit.exception(run_id, f"rule:{key}", "rule_review", "GROUP", SEV[sev], text, f"source: {url}. Read it, update rules/*.json, sign the file.", source=url)
        audit.resolve_stale(run_id, "rule:")
    mem.write_text(json.dumps(state, ensure_ascii=False))
    md = [f"# Rule watch, {today}\n", f"{summary}. The watcher reports, a person changes the rules.\n"]
    for sev, title in (("HIGH", "Decide now"), ("MED", "Source needs a look"), ("INFO", "For information")):
        rows = [f for f in found if f[0] == sev]
        md.append(f"## {title} ({len(rows)})\n")
        md += [f"- {t}{' [' + ', '.join(c) + ']' if c else ''} <{u}>" for _, _, t, u, c in rows] + [""]
    path = folder / f"digest_{today}.md"
    path.write_text("\n".join(md))
    return {"summary": summary, "findings": [{"severity": s, "text": t, "url": u, "covers": c} for s, _, t, u, c in found], "digest": os.path.relpath(path), "date": today.isoformat()}
