# Rules for Claude Code in this repo

This code automates accounting. A wrong entry is worse than no entry, so these rules come first.

1. **Never post.** Code may create Odoo drafts and proposals. Only `acctauto/approve.py` posts, and only
   for a named human whose role covers the amount. Never add a code path, flag or MCP tool that bypasses it.
2. **Fail closed.** A missing field, an unreadable document, a total that does not tie, an opening balance
   that differs from the ledger: stop that item with a reason. Never estimate, round away or default a value.
3. **Deterministic accounting.** Matching, coding, VAT, revenue and FX rules are code, reviewed and tested.
   A model may only extract fields from a document into a fixed schema, and its output is validated like any input.
4. **Policy before code.** Accounting treatments live in `policy.json`, signed off by the controller. If a
   change needs a new treatment, write it there and ask; do not decide it in code.
5. **Every control has a planted case.** A new check gets a planted problem in `seed.py` (recorded in
   `data/planted.json`) and must keep the scorecard at all caught, all clean items unflagged, zero false alarms.
6. **Idempotent.** A rerun must propose nothing new and change nothing in Odoo (`test_rerun_is_idempotent`).
7. **Prove against an outside source.** Bank vs statement, clearing vs processor, liability vs schedule,
   one entity vs the other. A check that only compares Odoo with itself proves little.
8. Run `scripts/demo.sh` and `pytest -q tests` before calling a change done, and read the close pack.
