"""Thin JSON-RPC client for Odoo's external API (execute_kw).

Connection comes from the environment (ODOO_URL, ODOO_DB, ODOO_USER, ODOO_PASSWORD); the
defaults point at the local docker-compose instance. Nothing in this module posts entries:
posting is done only by audit.approve(), after a named human approves a proposal.
"""
from __future__ import annotations

import itertools
import os

import httpx


class OdooError(RuntimeError):
    pass


class Odoo:
    def __init__(self, url=None, db=None, user=None, password=None, timeout=60.0):
        self.url = (url or os.environ.get("ODOO_URL", "http://127.0.0.1:8069")).rstrip("/")
        self.db = db or os.environ.get("ODOO_DB", "acctdemo")
        self.user = user or os.environ.get("ODOO_USER", "admin")
        self._pw = password or os.environ.get("ODOO_PASSWORD", "admin")
        self._http = httpx.Client(timeout=timeout)
        self._ids = itertools.count(1)
        self.uid = self._call("common", "login", self.db, self.user, self._pw)
        if not self.uid:
            raise OdooError("login refused")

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

    def create(self, model, vals, company=None):
        ctx = {"allowed_company_ids": [company]} if company else None
        return self.x(model, "create", vals, context=ctx)

    def one(self, model, domain, fields=("id",), company=None):
        rows = self.search_read(model, domain, fields, company=company, limit=2)
        if len(rows) != 1:
            raise OdooError(f"{model} {domain}: expected 1 row, got {len(rows)}")
        return rows[0]
