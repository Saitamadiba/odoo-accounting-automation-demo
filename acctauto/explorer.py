"""out/frameworks.html: pick a framework, read its rules, see what this close looks like under it. One file, works offline."""
from __future__ import annotations

import json
from pathlib import Path

from .config import OUT, RULES

TEMPLATE = Path(__file__).with_name("explorer.html")


def build(st: dict) -> Path:
    data = {"fw": json.loads((RULES / "frameworks.json").read_text()), "vat": json.loads((RULES / "vat_rates.json").read_text()),
            "bridge": st["bridge"], "watch": st.get("rulewatch")}
    OUT.mkdir(exist_ok=True)
    f = OUT / "frameworks.html"
    f.write_text(TEMPLATE.read_text().replace("/*DATA*/null", json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")))
    return f
