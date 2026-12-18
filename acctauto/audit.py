"""Audit trail and approval gate.

Every result of a run is either a PROPOSAL (a draft in Odoo or an action ready to apply) or an
EXCEPTION (something a person must look at). Nothing is posted until a named person approves a
proposal; the bot that prepared it can never approve it. Before applying, the approval re-reads
Odoo and refuses if the draft or the open items changed since the proposal was made.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone

from .config import AUDIT_DB, PREPARER

SCHEMA = """
CREATE TABLE IF NOT EXISTS proposals(
  id INTEGER PRIMARY KEY, natural_key TEXT UNIQUE, run_id TEXT, kind TEXT, entity TEXT, title TEXT,
  amount REAL, currency TEXT, approver_role TEXT, source TEXT, source_sha256 TEXT, rule TEXT,
  payload TEXT, payload_sha256 TEXT, odoo_model TEXT, odoo_id INTEGER, status TEXT,
  created_at TEXT, decided_by TEXT, decided_at TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS exceptions(
  id INTEGER PRIMARY KEY, natural_key TEXT UNIQUE, run_id TEXT, kind TEXT, entity TEXT, severity TEXT,
  title TEXT, detail TEXT, amount REAL, currency TEXT, source TEXT, status TEXT, created_at TEXT,
  updated_at TEXT, resolved_at TEXT);
CREATE TABLE IF NOT EXISTS mail(message_id TEXT PRIMARY KEY, at TEXT, sender TEXT, subject TEXT, status TEXT, files TEXT);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, at TEXT, actor TEXT, action TEXT, ref TEXT, detail TEXT);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


class Audit:
    def __init__(self, path=AUDIT_DB):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def log(self, actor, action, ref, detail=""):
        self.db.execute("INSERT INTO events(at,actor,action,ref,detail) VALUES(?,?,?,?,?)",
                        (now(), actor, action, ref, detail if isinstance(detail, str) else json.dumps(detail, default=str)))
        self.db.commit()

    # ---- proposals ---------------------------------------------------------------------------
    def proposal(self, natural_key):
        return self.db.execute("SELECT * FROM proposals WHERE natural_key=?", (natural_key,)).fetchone()

    def propose(self, run_id, natural_key, kind, entity, title, amount, currency, approver_role, source,
                source_sha256, rule, payload, odoo_model=None, odoo_id=None) -> int:
        old = self.proposal(natural_key)
        if old and old["status"] in ("proposed", "approved"):
            return old["id"]                      # idempotent: a rerun never proposes twice
        if old:                                   # rejected earlier and proposed again: keep history
            self.db.execute("UPDATE proposals SET natural_key=natural_key||'#'||id WHERE id=?", (old["id"],))
        cur = self.db.execute(
            "INSERT INTO proposals(natural_key,run_id,kind,entity,title,amount,currency,approver_role,source,"
            "source_sha256,rule,payload,payload_sha256,odoo_model,odoo_id,status,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'proposed',?)",
            (natural_key, run_id, kind, entity, title, round(amount, 2), currency, approver_role, source,
             source_sha256, rule, json.dumps(payload, default=str), digest(payload), odoo_model, odoo_id, now()))
        self.db.commit()
        self.log(PREPARER, "propose", f"P-{cur.lastrowid}", title)
        return cur.lastrowid

    def proposals(self, status=None, kind=None):
        q, a = "SELECT * FROM proposals WHERE 1=1", []
        if status:
            q += " AND status=?"; a.append(status)
        if kind:
            q += " AND kind=?"; a.append(kind)
        return self.db.execute(q + " ORDER BY id", a).fetchall()

    def decide(self, pid, status, by, note=""):
        self.db.execute("UPDATE proposals SET status=?, decided_by=?, decided_at=?, note=? WHERE id=?",
                        (status, by, now(), note, pid))
        self.db.commit()
        self.log(by, status, f"P-{pid}", note)

    # ---- exceptions ----------------------------------------------------------------------------
    def exception(self, run_id, natural_key, kind, entity, severity, title, detail, amount=None, currency=None, source=""):
        old = self.db.execute("SELECT id FROM exceptions WHERE natural_key=?", (natural_key,)).fetchone()
        if old:
            self.db.execute("UPDATE exceptions SET run_id=?, title=?, detail=?, amount=?, severity=?, status='open', "
                            "updated_at=?, resolved_at=NULL WHERE id=?",
                            (run_id, title, detail, amount, severity, now(), old["id"]))
            self.db.commit()
            return old["id"]
        cur = self.db.execute(
            "INSERT INTO exceptions(natural_key,run_id,kind,entity,severity,title,detail,amount,currency,source,status,"
            "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,'open',?,?)",
            (natural_key, run_id, kind, entity, severity, title, detail, amount, currency, source, now(), now()))
        self.db.commit()
        return cur.lastrowid

    def resolve_stale(self, run_id, prefix):
        """Exceptions of this area not raised again by this run are resolved (the cause went away)."""
        rows = self.db.execute("SELECT id FROM exceptions WHERE status='open' AND natural_key LIKE ? AND run_id!=?",
                               (prefix + "%", run_id)).fetchall()
        for r in rows:
            self.db.execute("UPDATE exceptions SET status='resolved', resolved_at=? WHERE id=?", (now(), r["id"]))
        self.db.commit()
        return len(rows)

    def exceptions(self, status="open", kind=None, entity=None):
        q, a = "SELECT * FROM exceptions WHERE 1=1", []
        if status:
            q += " AND status=?"; a.append(status)
        if kind:
            q += " AND kind=?"; a.append(kind)
        if entity:
            q += " AND entity=?"; a.append(entity)
        return self.db.execute(q + " ORDER BY id", a).fetchall()


def check_approver(by: str):
    if not by or not by.strip():
        raise PermissionError("an approval needs the approver's name")
    if by.strip().lower() == PREPARER:
        raise PermissionError("segregation of duties: the preparer cannot approve its own proposals")
