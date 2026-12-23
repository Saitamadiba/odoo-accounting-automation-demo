"""Thin JSON-RPC client for Odoo's external API (execute_kw).

Connection comes from the environment (ODOO_URL, ODOO_DB, ODOO_USER, ODOO_PASSWORD). The default user is the
bot, whose Odoo account can prepare drafts but not post: Odoo refuses it, whatever this code does. Its password,
like those of the demo approvers, is random and written by the seed to .demo_users.json (local, not in git).
"""
from __future__ import annotations

import itertools
import json
import os

import httpx

from .config import BOT_LOGIN, DEMO_USERS


class OdooError(RuntimeError):
    pass


def demo_password(login: str) -> str | None:
    return json.loads(DEMO_USERS.read_text()).get(login) if DEMO_USERS.exists() else None


class Odoo:
    def __init__(self, url=None, db=None, user=None, password=None, timeout=60.0):
        self.url = (url or os.environ.get("ODOO_URL", "http://127.0.0.1:8069")).rstrip("/")
        self.db = db or os.environ.get("ODOO_DB", "acctdemo")
        self.user = user or os.environ.get("ODOO_USER", BOT_LOGIN)
        self._pw = password or (os.environ.get("ODOO_PASSWORD") if not user else None) or (demo_password(self.user) if self.user == BOT_LOGIN else None)
        if not self._pw:
            raise OdooError(f"no password for {self.user}")
        self._http = httpx.Client(timeout=timeout)
        self._ids = itertools.count(1)
        self.uid = self._call("common", "login", self.db, self.user, self._pw)
        if not self.uid:
            raise OdooError(f"login refused for {self.user}")

    def _call(self, service, method, *args):
        body = {"jsonrpc": "2.0", "method": "call", "id": next(self._ids),
                "params": {"service": service, "method": method, "args": list(args)}}
        r = self._http.post(f"{self.url}/jsonrpc", json=body)
        r.raise_for_status()
        d = r.json()
        if "error" in d:
            e = d["error"].get("data", {})
            raise OdooError(e.get("message") or str(d["error"])[:500])
        return d.get("result")

    def x(self, model, method, *args, context=None, **kw):
        if context:
            kw["context"] = context
        return self._call("object", "execute_kw", self.db, self.uid, self._pw, model, method, list(args), kw)

    # small helpers
    def search_read(self, model, domain=(), fields=(), company=None, **kw):
        ctx = {"allowed_company_ids": [company]} if company else None
        return self.x(model, "search_read", list(domain), fields=list(fields), context=ctx, **kw)

    def gate(self, method, *args, **kw):
        """A call to the approval gate inside Odoo (odoo_addons/acctauto_guard): one call, one transaction."""
        return self.x("acctauto.gate", method, *args, **kw)

    def create(self, model, vals, company=None):
        ctx = {"allowed_company_ids": [company]} if company else None
        return self.x(model, "create", vals, context=ctx)

    def one(self, model, domain, fields=("id",), company=None):
        rows = self.search_read(model, domain, fields, company=company, limit=2)
        if len(rows) != 1:
            raise OdooError(f"{model} {domain}: expected 1 row, got {len(rows)}")
        return rows[0]
