# odoo-accounting-automation-demo

A month-end close for a two-company, three-currency group, automated on **Odoo 18 Community**
through its external API. It shows how accounting automation stays **correct and controlled**,
not only fast: the bot prepares drafts and proposals, a named person approves, and every check
fails closed. An automation that posts a wrong entry is worse than no automation.

The group is synthetic: **Demo Group Inc.** (USD, Odoo's generic chart; sells app subscriptions
through a payment processor) and **Demo Group GmbH** (EUR, German SKR03 chart; development and
licences, invoices Inc. for its services). Every company, person, invoice and bank account is fictional.

## Where to start (for a reviewer, about 20 minutes)

1. [`sample_output/close_pack_2026-11.html`](sample_output/close_pack_2026-11.html): what the controller receives, with every exception and its reason.
2. [`CLAUDE.md`](CLAUDE.md): the rules Claude Code works under in this repo (never post, fail closed, every control has a planted case).
3. [`odoo_addons/acctauto_guard/models/gate.py`](odoo_addons/acctauto_guard/models/gate.py): the only way to post, inside Odoo; [`tests/test_gate.py`](tests/test_gate.py) attacks it.
4. [`acctauto/ap.py`](acctauto/ap.py) and [`acctauto/processor.py`](acctauto/processor.py): the invoice controls and the payment-processor reconciliation.
5. [`tests/test_integration.py`](tests/test_integration.py): the scorecard and the idempotency test.

## Results (November 2026 close, one laptop, about 90 seconds including building the database)

| area | input | done by the automation | left for a person |
|---|---|---|---|
| E-mail intake | 34 mails | 30 accepted, attachments filed | 4 stopped: imitated sender, forged sender, program named .pdf, download link |
| Accounts payable | 26 vendor PDFs (German and English layouts, 3 currencies, 2 scans) | 16 draft bills with PO link or coding, approval route by amount; one scan read by a local model | 10, each with the reason |
| Bank, 2 companies | 29 statement lines, EUR and USD | imported, 22 matches proposed (by reference, by payer IBAN + amount, many-to-one, bank-charge write-off, payouts) | 7 |
| Payment processor | 57,256 balance transactions, 13 weekly payouts | each payout proved by its transactions, matched to the bank, clearing account tied to the processor balance | 2 |
| Vendor statements | 4 statements | every difference traced to a line: not received, held, amount differs | 3 lines |
| Accruals | receipts, statements, held invoices, contracts | 7 accruals, reversed on 1 December | 2 invoices too doubtful to accrue |
| Depreciation | asset register | charge per asset, register proved against the ledger | 1 asset missing from the register |
| Credit losses | open receivables by age | allowance on amounts net of VAT, draft entry | - |
| Customer reminders | 5 overdue customers | 2 letters written; 2 customers held because their payment is already in the bank | 1 collection decision |
| Revenue (IFRS 15) | 54,409 subscription orders (17,901 in November) | daily deferral schedule, refunds and chargebacks, roll-forward, draft release entry 290,833.94 USD | the tie-out difference |
| FX (IAS 21) | open foreign-currency balances in both companies | revaluation at the closing rate, draft entry, automatic reversal on 1 December | - |
| Intercompany | GmbH receivable vs Inc. payable | matched invoice by invoice in EUR, USD view for consolidation | 2 differences |
| Group accounts | both trial balances | translation, elimination of agreed balances, translation difference proved from the rates | marked DRAFT while the 2 differences are open |
| Close | trial balance, bank proof, suspense, drafts, flux | 25 checks, flux with draft commentary, close checklist with workday deadlines, close pack | 4 flux reviews |

**Scorecard.** The seed plants 48 cases (problems, and traps where the right answer is to do nothing) and records them in `data/planted.json`:
**48 / 48 handled**, the **15 / 15** clean invoices drafted without a flag, **0 false alarms**
(`tests/test_integration.py` asserts all three). The close pack is in `out/close_pack_2026-11.html`; a copy from a run on 23 December 2026 is in
[`sample_output/`](sample_output/), so it can be read without installing anything.

| planted problem | how it is caught |
|---|---|
| invoice re-sent as a scan; invoice already booked in October as `KB-2026-0412`, now `KB20260412` | vendor + normalised number, against every bill in Odoo and earlier files of the same inbox |
| net + VAT ≠ total; 16 % VAT on a German invoice | arithmetic within 0.02; VAT rate allowed for the company and the vendor's country |
| unknown vendor; **bank details changed** on a real vendor's invoice | vendor master by VAT ID then exact name; IBAN must equal the master: **hold, call back on the number in the master file** (payment fraud) |
| price 8 % above the PO; 10 chairs billed, 6 received; invoice in EUR on a GBP PO | 2-way price (2 % tolerance), 3-way quantity (received − already billed), PO currency |
| readable scan; unreadable scan | two independent local readers must agree (below); if they do not, a person reads it |
| reminder due to a customer who has paid | the open bank exception naming the customer blocks the letter |
| invoice on the vendor's statement that never arrived | reported, and accrued so that the cost is in November |
| partial payment, overpayment, second payment of a paid invoice, unknown payer, two open items of the same amount and no reference | reasons and next step stated; nothing is matched on a guess |
| chargeback in the processor export but not in the ledger; payout short by 5.00 in the bank; deposit from an unknown sender; payout in transit at month end | day-by-day comparison of ledger settlements with the export; the in-transit payout is a reconciling item, not an error |
| contract liability in the ledger 13.01 above the IFRS 15 schedule | tie-out, explained automatically by the unbooked chargeback above |
| Inc. keyed the October intercompany invoice as 48,500 instead of 45,800; Inc. never booked the November recharge | invoice-by-invoice intercompany match in the invoice currency |
| EUR, USD and GBP open items at historical rates | IAS 21 revaluation per (account, partner, currency); after posting, a check proves nothing is left to revalue |
| marketing doubled, legal fees six-fold | flux above 25 % **and** 5,000, with the vendors and entry counts that explain it |

## Controls (why the numbers can be trusted)

- **The bot cannot post, and Odoo enforces it.** The bot has its own Odoo account, which may create drafts and nothing
  else. A small Odoo module ([`odoo_addons/acctauto_guard`](odoo_addons/acctauto_guard)) also closes the indirect ways, such as
  writing the state field, scheduling an automatic posting or moving a line into a posted entry.
- **A signed-in person approves.** `acctauto approve --login ...` signs in to Odoo; name and role come from there, never from the
  command line. Odoo checks the limit again (AP lead ≤ 2,500, Finance manager ≤ 15,000, CFO above, `limits.json`), whoever
  prepared an entry cannot approve it, and Odoo's own history shows who did. Approvers cannot post around the gate either.
- **Check and posting are one step.** A proposal carries a fingerprint of the draft (accounts, amounts, tax, vendor, bank account,
  dates). Odoo compares and posts in the same database transaction, so an edit made in between is refused, even
  if the total is unchanged. Payment runs and reminders are re-checked just before their file is written.
- **Fail closed.** Missing field, unreadable PDF, statement opening balance ≠ ledger, Odoo-computed
  total ≠ invoice total: the item stops with a reason, and nothing is estimated.
- **Idempotent.** Each bank line is imported once (by the bank's line id), each invoice drafted once
  (by file SHA-256, with recovery of a draft left by an interrupted run); a rerun proposes nothing new
  (tested). A payment run exists once per date; while not released it is superseded, never duplicated.
- **No double payment.** The payment run leaves out bills already paid per the bank statement,
  intercompany balances (settled by netting) and vendors on hold.
- **Policy approved, to the character.** A controller signs in and approves the exact content of `policy.json`, `rules/frameworks.json`
  and `rules/vat_rates.json` (SHA-256). The approval is kept in Odoo, where the bot can read but not write it. Change one character
  and nothing runs until a controller approves again.
- **Audit trail.** `audit.db`: source file hash → rule → Odoo record → approver, role and time; the PDF is attached to the bill.
- **Attacked, not only tested.** [`tests/test_gate.py`](tests/test_gate.py) signs in as the bot and tries 19 ways to post or to approve
  itself, directly against Odoo. It also edits a draft while an approval is running.

**Limits of these controls.** An Odoo administrator can still do anything: keep that account away from the bot and the approvers.
The demo keeps all passwords in one local file (`.demo_users.json`, random, not in git) so that it can run unattended; in real use each
person has their own login, with two-factor or single sign-on and an API key. The proposal queue (`audit.db`) is a local file.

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
- **Scans: local by default, see the next section.** `ACCTAUTO_SCAN=claude` sends the image to Claude
  (`claude-opus-5-5`, structured output) instead. This path is tested with a fake client only, not yet
  against the live API. Matching, posting and the accounting rules are deterministic code, never a model.
- **Read-only MCP server** (`python -m acctauto mcp`): an assistant can read the checklist, the
  exceptions, a proposal's full history, account balances and the revenue roll-forward, and explain
  them. It has no tool that posts or approves. `claude mcp add acctauto -- .venv/bin/python -m acctauto mcp`

## Invoice scans that never leave the machine

For a company that puts privacy first, no invoice goes to an outside API. `ACCTAUTO_SCAN=local` is the default:

1. A vision model (`qwen2.5vl:7b` in Ollama) fills a fixed schema from the image, about 40 seconds a page.
2. Tesseract reads the same page. Every key value must appear whole in its text, otherwise the invoice goes to a person.
3. The bank account is taken from the OCR text and must pass the IBAN checksum, then equal the vendor master.

Any Ollama address that is not on this machine is refused. In testing, the model invented a complete
invoice (amounts, PO, bank account) from a badly degraded scan: step 2 rejected it. One model alone is not a control.
`ACCTAUTO_SCAN=off` sends every scan to a person, and so does a machine without Ollama.

## Accounting frameworks

IFRS, US GAAP, Swiss GAAP FER, Swiss Code of Obligations, German HGB, French PCG, UK FRS 102, Japanese GAAP,
Chinese standards and Ind AS. Rules, references and demo rates are data in `rules/frameworks.json`.

- `python -m acctauto frameworks` compares the result of this close under all ten; `frameworks hgb` shows one.
- `out/frameworks.html` is the same as a page: pick one, compare two, look up VAT by country and date.
- `python -m acctauto framework swiss_co --login LOGIN` changes the reporting framework. It drives the currency, credit loss
  and depreciation entries, needs a signed-in controller, and is refused once such entries exist for the period.

**Limits.** The comparison covers credit losses, depreciation and unrealised currency results. Revenue and consolidation
use one method for all ten, and differences such as leases, goodwill or inventories are not modelled.
Opening balances are not restated. Loss rates and useful lives are demo inputs. Each rule says how it was checked;
most are well-established rules whose text was not re-read. This is not professional advice: confirm it with your auditor.

## Rule watcher

`python -m acctauto rules` reads official websites and compares them with the rule files:

- **VAT**: the EU table for 27 countries, and the tax authority pages of Switzerland, the UK, Singapore and Japan. Rates carry
  start and end dates, so an invoice is checked with the rates of its own date.
- **Laws and standards**: the text of a law (any changed word is shown), news of the standard setters, and rules
  already decided that come into force within 400 days.
- **It never changes a rule.** A person updates the file. A changed law stays open until `rules --ack ID --login LOGIN`.
- **Silence is checked too.** A page that is down, empty or without recent news is reported. FASB and the Indian ministry
  refuse automated access and the Swiss law site loads by script: they are listed as monthly manual checks, not worked around.

Cron, every Monday: `0 7 * * 1 cd /path && .venv/bin/python -m acctauto rules`

## E-mail intake

Set `ACCTAUTO_IMAP_HOST`, `ACCTAUTO_IMAP_USER` and `ACCTAUTO_IMAP_PASSWORD` to read a real mailbox (read-only, tested with a fake
server only); without them the demo reads `data/mail`. Sender checks are trusted only from the company's own mail server.
Links are never opened. Reminder letters are written to `out/outbox` after approval; nothing is sent.

## Run it

Needs Docker and Python 3.12. For scans: Tesseract, Poppler and Ollama with `ollama pull qwen2.5vl:7b` (6 GB), all optional. Odoo listens on 127.0.0.1 only.

```bash
docker compose up -d
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
./scripts/demo.sh                 # fresh database -> seed -> run -> approve -> run -> close -> approve -> close -> report
.venv/bin/python -m pytest -q tests
open http://127.0.0.1:8069        # admin / admin: look at the drafts, the reconciliations, the entries
```

Step by step: `python -m acctauto run`, `proposals`, `exceptions`,
`approve P-12 --login finance.manager@demo-group.example`, `reject`, `policy`, `close`, `report`, `remind`.
On a schedule (cron), e.g. during the close: `30 7 * * 1-5 cd /path && .venv/bin/python -m acctauto run`
and `0 9 * * 1-5 cd /path && .venv/bin/python -m acctauto remind`.

## Layout

| file | what it does |
|---|---|
| `acctauto/seed.py` | builds the group in Odoo (companies, charts, rates, vendors, POs, Sept-Oct history) and the November inputs, with the answer key |
| `acctauto/mail_intake.py` | mailbox or folder → inbox, with sender and attachment checks |
| `acctauto/extract.py`, `local_scan.py`, `llm.py` | PDF → fields: deterministic parser; scans by two local readers, or Claude |
| `acctauto/vendor_statements.py`, `accruals.py`, `assets.py`, `receivables.py` | statements, accruals, depreciation, credit losses and reminders |
| `acctauto/consolidation.py` | translation, eliminations, proof of the translation difference |
| `acctauto/frameworks.py`, `vat.py`, `rulewatch.py`, `explorer.py`, `rules/` | frameworks and VAT as data, rule watcher, comparison page |
| `acctauto/ap.py` | AP controls, draft bills, payment run |
| `acctauto/cash.py` | statement import with opening-balance proof, matching passes |
| `acctauto/processor.py` | processor reconciliation in three steps |
| `acctauto/revenue.py`, `monthend.py` | IFRS 15 schedule; release, FX, intercompany, TB checks, flux, checklist |
| `odoo_addons/acctauto_guard/` | Odoo module: roles, what the bot may do, the approval gate, policy approvals |
| `acctauto/identity.py`, `approve.py`, `audit.py` | sign-in, applying a proposal through the gate, audit trail |
| `acctauto/report.py`, `mcp_server.py` | close pack and scorecard; read-only MCP server |

## Using another ERP

Odoo is the example ERP here because its API is open and free to run locally. The approach does not depend on it.

**What carries over unchanged:** the control design and the attacks that test it (drafts only, signed-in approvers with limits, one-step
check and posting, fail closed, idempotent reruns), the matching rules, the accounting treatments in `policy.json`, the checks
against outside sources (bank statement, processor export, the other entity), the planted-case scorecard and the audit trail.

**What would be rewritten:** the approval gate, using the target ERP's own roles and approval workflow, and the code that reads and writes the ledger. Today it is not one swappable layer. The connection
is `acctauto/odoo.py` (60 lines), and the calls on Odoo objects such as `account.move` (journal entries and bills),
`account.move.line`, `res.partner` (vendors and customers) and `account.bank.statement.line` sit in about 12 modules.
On another ERP, these become calls to its own API: for NetSuite, for example, vendor bills, journal entries and bank
data through its REST or SuiteTalk services.

**How the port would be done:** first move every ledger read and write behind one interface (`find_bills`, `draft_bill`,
`open_items`, `post_approved`…), with Odoo as its first implementation, and check that the scorecard stays at 48 / 48,
15 / 15 and 0 false alarms. Then write the second implementation for the target ERP and rerun the same planted cases
on its sandbox. The ERP changes; the test that proves the controls work stays the same.

## Not built (yet), stated plainly

Sending the reminder letters, customer invoice generation, prepayments, e-invoicing formats (XRechnung, Peppol), VAT returns,
leases, deferred tax, restatement of opening balances when the framework changes, and consolidation beyond two fully
owned companies. With a real ERP the same design applies: deterministic rules, drafts, an approval gate, and checks
that prove the ledger against an outside source.

## Licence

Source-available for **evaluation only**, under the [PolyForm Strict License 1.0.0](LICENSE.md): you may
read and run it for personal study or noncommercial evaluation. Commercial use, modification and
redistribution are not permitted. For any other use, ask the author.
