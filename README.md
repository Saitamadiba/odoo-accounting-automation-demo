# odoo-accounting-automation-demo

A month-end close for a two-company, three-currency group, automated on **Odoo 18 Community**
through its external API. It shows how accounting automation stays **correct and controlled**,
not only fast: the bot prepares drafts and proposals, a named person approves, and every check
fails closed. An automation that posts a wrong entry is worse than no automation.

The group is synthetic: **Demo Group Inc.** (USD, Odoo's generic chart; sells app subscriptions
through a payment processor) and **Demo Group GmbH** (EUR, German SKR03 chart; development and
licences, invoices Inc. for its services). Every company, person, invoice and bank account is fictional.

## Results (November 2026 close, one laptop, about a minute including building the database)

| area | input | done by the automation | left for a person |
|---|---|---|---|
| Accounts payable | 25 vendor PDFs (German and English layouts, 3 currencies) | 15 draft bills with PO link or coding, approval route by amount | 10, each with the reason |
| Bank, 2 companies | 29 statement lines, EUR and USD | imported, 22 matches proposed (by reference, by payer IBAN + amount, many-to-one, bank-charge write-off, payouts) | 7 |
| Payment processor | 57,256 balance transactions, 13 weekly payouts | each payout proved by its transactions, matched to the bank, clearing account tied to the processor balance | 2 |
| Revenue (IFRS 15) | 54,409 subscription orders (17,901 in November) | daily deferral schedule, refunds and chargebacks, roll-forward, draft release entry 290,833.94 USD | the tie-out difference |
| FX (IAS 21) | open foreign-currency balances in both companies | revaluation at the closing rate, draft entry, automatic reversal on 1 December | - |
| Intercompany | GmbH receivable vs Inc. payable | matched invoice by invoice in EUR, USD view for consolidation | 2 differences |
| Close | trial balance, bank proof, suspense, drafts, flux | 15 checks, flux with draft commentary, close checklist with workday deadlines, close pack | 3 flux reviews |

**Scorecard.** The seed plants 27 problems and records them in `data/planted.json`:
**27 / 27 caught**, the **15 / 15** clean invoices drafted without a flag, **0 false alarms**
(`tests/test_integration.py` asserts all three). The close pack is in `out/close_pack_2026-11.html`.

| planted problem | how it is caught |
|---|---|
| invoice re-sent as a scan; invoice already booked in October as `KB-2026-0412`, now `KB20260412` | vendor + normalised number, against every bill in Odoo and earlier files of the same inbox |
| net + VAT ≠ total; 16 % VAT on a German invoice | arithmetic within 0.02; VAT rate allowed for the company and the vendor's country |
| unknown vendor; **bank details changed** on a real vendor's invoice | vendor master by VAT ID then exact name; IBAN must equal the master: **hold, call back on the number in the master file** (payment fraud) |
| price 8 % above the PO; 10 chairs billed, 6 received; invoice in EUR on a GBP PO | 2-way price (2 % tolerance), 3-way quantity (received − already billed), PO currency |
| scanned invoice with no text layer | never guessed: manual queue, or Claude reads the image (below) |
| partial payment, overpayment, second payment of a paid invoice, unknown payer, two open items of the same amount and no reference | reasons and next step stated; nothing is matched on a guess |
| chargeback in the processor export but not in the ledger; payout short by 5.00 in the bank; deposit from an unknown sender; payout in transit at month end | day-by-day comparison of ledger settlements with the export; the in-transit payout is a reconciling item, not an error |
| contract liability in the ledger 13.01 above the IFRS 15 schedule | tie-out, explained automatically by the unbooked chargeback above |
| Inc. keyed the October intercompany invoice as 48,500 instead of 45,800; Inc. never booked the November recharge | invoice-by-invoice intercompany match in the invoice currency |
| EUR, USD and GBP open items at historical rates | IAS 21 revaluation per (account, partner, currency); after posting, a check proves nothing is left to revalue |
| marketing doubled, legal fees six-fold | flux above 25 % **and** 5,000, with the vendors and entry counts that explain it |

## Controls (why the numbers can be trusted)

- **Drafts and proposals only.** Bills and journals are created as Odoo drafts; bank matches are
  proposals. `acctauto approve` applies them, and only for a named person whose role covers the
  amount (AP lead ≤ 2,500, Finance manager ≤ 15,000, CFO above). **The bot can never approve its own work**.
- **Re-check before applying.** Approval re-reads Odoo and refuses if the draft, the journal lines,
  the statement line or the open items changed since the proposal (tested: an edited draft is refused).
- **Fail closed.** Missing field, unreadable PDF, statement opening balance ≠ ledger, Odoo-computed
  total ≠ invoice total: the item stops with a reason, and nothing is estimated.
- **Idempotent.** Each bank line is imported once (by the bank's line id), each invoice drafted once
  (by file SHA-256, with recovery of a draft left by an interrupted run); a rerun proposes nothing new
  (tested). A payment run exists once per date; while not released it is superseded, never duplicated.
- **No double payment.** The payment run leaves out bills already paid per the bank statement,
  intercompany balances (settled by netting) and vendors on hold.
- **Policy signed off.** `policy.json` holds the accounting policy (IFRS 15 pattern, principal vs
  agent, refunds, IAS 21 rates); the automation refuses to run unless a controller signed it.
- **Audit trail.** `audit.db`: source file hash → rule → Odoo record → approver, role and time; the PDF is attached to the bill.

## Accounting choices (in `policy.json`, to be confirmed by the group's controller)

- **IFRS 15.** A subscription paid upfront is a contract liability released by day over its term.
  The group controls the service, so it is the principal: revenue gross, processor fees an expense.
  A refund lowers the transaction price: revenue already recognised on the refunded part is reversed.
- **IAS 21.** The contract liability is non-monetary: it stays at the USD amount of the payment date
  and is never revalued. Receivables and payables in foreign currency, intercompany included, are
  revalued at the closing rate; the entry reverses on the first day of the next period.
- **VAT.** German purchases at 19 % / 7 % input tax. Foreign vendors invoice without VAT; the
  reverse-charge code is left for the tax team to confirm (the demo books them without tax).

## Claude and MCP

- **Built with Claude Code**, steered by the rules in `CLAUDE.md` (never post, fail closed, test
  every control on planted data before trusting it).
- **Reading scans (optional).** `ACCTAUTO_LLM=1` lets Claude (`claude-opus-5-5`, structured output)
  read an invoice that has no text layer. The model only fills a fixed schema; its output goes
  through the same validation as the parser's, and the proposal says "AI-extracted: compare with
  the image". Credentials: `ant auth login`, or `ANTHROPIC_API_KEY`. Matching, posting and the
  accounting rules are deterministic code, never the model.
- **Read-only MCP server** (`python -m acctauto mcp`): an assistant can read the checklist, the
  exceptions, a proposal's full history, account balances and the revenue roll-forward, and explain
  them. It has no tool that posts or approves. `claude mcp add acctauto -- .venv/bin/python -m acctauto mcp`

## Run it

Needs Docker and Python 3.12. Odoo listens on 127.0.0.1 only.

```bash
docker compose up -d
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
./scripts/demo.sh                 # fresh database -> seed -> run -> approve -> run -> close -> report
.venv/bin/python -m pytest -q tests
open http://127.0.0.1:8069        # admin / admin: look at the drafts, the reconciliations, the entries
```

Step by step: `python -m acctauto run`, `proposals`, `exceptions`,
`approve P-12 --by "Name" --role "Finance manager"`, `reject`, `close`, `report`, `remind`.
On a schedule (cron), e.g. during the close: `30 7 * * 1-5 cd /path && .venv/bin/python -m acctauto run`
and `0 9 * * 1-5 cd /path && .venv/bin/python -m acctauto remind`.

## Layout

| file | what it does |
|---|---|
| `acctauto/seed.py` | builds the group in Odoo (companies, charts, rates, vendors, POs, Sept-Oct history) and the November inputs, with the answer key |
| `acctauto/extract.py`, `llm.py` | PDF → fields: deterministic parser; optional Claude extraction for scans |
| `acctauto/ap.py` | AP controls, draft bills, payment run |
| `acctauto/cash.py` | statement import with opening-balance proof, matching passes |
| `acctauto/processor.py` | processor reconciliation in three steps |
| `acctauto/revenue.py`, `monthend.py` | IFRS 15 schedule; release, FX, intercompany, TB checks, flux, checklist |
| `acctauto/approve.py`, `audit.py` | approval gate, role limits, re-checks, audit trail |
| `acctauto/report.py`, `mcp_server.py` | close pack and scorecard; read-only MCP server |

## Not built (yet), stated plainly

Email intake (the inbox is a folder), vendor statement reconciliation, invoice generation and
dunning, the ECL provision, accruals and prepayments, depreciation, the consolidation itself
(intercompany differences and the USD view are prepared, not eliminated), e-invoicing formats and
multi-jurisdiction VAT rules. With a real ERP the same design applies: deterministic rules, drafts,
an approval gate, and checks that prove the ledger against an outside source.

## Licence

Source-available for **evaluation only**, under the [PolyForm Strict License 1.0.0](LICENSE.md): you may
read and run it for personal study or noncommercial evaluation. Commercial use, modification and
redistribution are not permitted. For any other use, ask the author.
