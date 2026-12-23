"""Who is approving: an Odoo login, never a name typed on the command line.

Name and role are read from Odoo after the sign-in. The password is asked on the terminal, or taken from
ACCTAUTO_PASSWORD (scripts). An Odoo API key works in its place, and is required once a user has two-factor
login; an account managed by the company's single sign-on uses one too.
"""
from __future__ import annotations

import getpass
import os
from dataclasses import dataclass

from .odoo import Odoo


@dataclass
class Person:
    o: Odoo
    name: str
    login: str
    role: str | None
    controller: bool

    def __str__(self):
        return f"{self.name} ({self.login})"


def sign_in(login: str, password: str | None = None) -> Person:
    o = Odoo(user=login, password=password or os.environ.get("ACCTAUTO_PASSWORD") or getpass.getpass(f"Odoo password or API key for {login}: "))
    me = o.gate("whoami")
    if me["preparer"]:
        raise PermissionError("segregation of duties: the preparer cannot approve its own proposals")
    if not me["role"] and not me["controller"]:
        raise PermissionError(f"{me['name']} is signed in, but is neither an approver nor a controller")
    return Person(o, me["name"], me["login"], me["role"], me["controller"])
