# Month-end close pack: Demo Group, November 2026

_Synthetic group on Odoo 18 Community. Every figure below was produced by `acctauto` against the live Odoo database; every posting was approved by a signed-in person (see the audit trail)._

## Scorecard against the planted problems

- **Planted problems caught: 48 / 48**; clean invoices drafted without a flag: **15 / 15**; false alarms: **0**.
- Volume: 26 vendor invoices, 29 bank lines in 2 currencies, 57,256 processor transactions, 17,901 November subscription orders (schedule over 54,409 orders).
- Queue: 52 proposals (51 approved and applied), 36 open exceptions for people.

| area | planted problem | caught | by |
|---|---|---|---|
| AP | duplicate_resent (016_scan_0007.pdf) | yes | E-5 duplicate |
| AP | duplicate_of_posted (017_kessler_KB20260412.pdf) | yes | E-6 duplicate |
| AP | arithmetic (018_vogel_VIT-26-0630.pdf) | yes | E-7 arithmetic |
| AP | vat_rate (019_hartmann_HG-26-11-127.pdf) | yes | E-8 vat_rate |
| AP | unknown_vendor (020_nordlicht_NE-2026-044.pdf) | yes | E-9 unknown_vendor |
| AP | bank_details_changed (021_brandt_BCH-2026-1131.pdf) | yes | E-10 bank_details_changed |
| AP | price_over_po (022_granite_GCS-3421.pdf) | yes | E-11 price_over_po |
| AP | qty_over_receipt (023_kessler_KB-2026-0495.pdf) | yes | E-12 qty_over_receipt |
| AP | currency_mismatch (024_thames_TDS-1209.pdf) | yes | E-13 currency_mismatch |
| AP | unreadable_scan (026_hartmann_HG-26-11-133.pdf) | yes | E-14 no_text_layer |
| Bank | partial_payment GMBH 2,784.60 | yes | E-16 partial_payment |
| Bank | overpayment GMBH 2,150.00 | yes | E-17 overpayment |
| Bank | unknown_payer GMBH 1,780.00 | yes | E-18 unknown_payer |
| Bank | already_paid GMBH 3,332.00 | yes | E-15 already_paid |
| Bank | ambiguous GMBH 2,915.50 | yes | E-19 ambiguous |
| Processor | unbooked chargeback txn_c014864 | yes | E-23 unbooked_processor_item |
| Processor | payout short in bank by 5.00 | yes | E-22 payout_short |
| Processor | payout po_0013 in transit at month end | yes | reconciling item (not an error) |
| Bank | unidentified deposit 1,250.00 | yes | E-21 unknown_payer |
| Revenue | ledger contract liability off by +13.01 | yes | E-24 deferred_revenue_tieout |
| Intercompany | amount_differs INV/2026/00025 | yes | E-30 intercompany_amount_differs |
| Intercompany | missing_in_inc INV/2026/00027 | yes | E-31 intercompany_missing_in_Inc |
| FX | EUR item INV/2026/00025 (INC) | yes | revalued at the closing rate |
| FX | USD item INV/2026/00021 (GMBH) | yes | revalued at the closing rate |
| FX | GBP item TDS-1187 (GMBH) | yes | revalued at the closing rate |
| Flux | INC 962000: 4 Bayview invoices in Nov vs 2 in Oct | yes | E-35 flux |
| Flux | GMBH 4950: EU trademark filing 9,500 in Nov | yes | E-36 flux |
| AP | scanned invoice (025_crescent_CA-77381.pdf) | yes | P-16 read, marked for comparison with the image |
| Mail | lookalike sender | yes | E-1 mail_lookalike_sender |
| Mail | forged sender | yes | E-2 mail_forged_sender |
| Mail | bad attachment | yes | E-3 mail_bad_attachment |
| Mail | link only | yes | E-4 mail_link_only |
| Vendor statement | missing invoice BAN-55399 | yes | E-25 statement_missing_invoice |
| Vendor statement | missing credit note KC-2026-0031 | yes | E-26 statement_missing_credit_note |
| Vendor statement | amount differs TDS-1187 | yes | E-27 statement_amount_differs |
| Assets | camera in the ledger, not in the asset register | yes | E-28 asset_register_tieout |
| Receivables | Nebel Games GmbH: 117 days overdue: a person decides | yes | E-29 collections_decision |
| Receivables | reminder level 3 to Polar Verlag GmbH | yes | reminder prepared |
| Receivables | reminder level 2 to Harbor Kids Media Inc. | yes | reminder prepared |
| Receivables | no reminder to Donau Health GmbH: has paid, the payment is not matched yet | yes | held, E-16 partial_payment, E-19 ambiguous |
| Receivables | no reminder to Rheinwerk Media AG: has paid, quoting the wrong invoice | yes | held, E-15 already_paid |
| Accruals | cost without a booked invoice: BAN-55399 2,950.00 | yes | accrued, reversed on 2026-12-01 |
| Accruals | cost without a booked invoice: PO-INC-0008 3,400.00 | yes | accrued, reversed on 2026-12-01 |
| Accruals | cost without a booked invoice: Audit 2,000.00 | yes | accrued, reversed on 2026-12-01 |
| Accruals | cost without a booked invoice: PO-GMBH-0016 1,314.00 | yes | accrued, reversed on 2026-12-01 |
| Accruals | cost without a booked invoice: PO-GMBH-0017 2,200.00 | yes | accrued, reversed on 2026-12-01 |
| Accruals | cost without a booked invoice: VIT-26-0630 2,800.00 | yes | accrued, reversed on 2026-12-01 |
| Accruals | cost without a booked invoice: HG-26-11-127 620.00 | yes | accrued, reversed on 2026-12-01 |

## Close checklist

| WD | due | task | status |
|---|---|---|---|
| 1 | 2026-12-01 | Bank statements imported, opening balances agree | done |
| 1 | 2026-12-01 | Mailbox read: no mail waiting for a person | 4 mails stopped |
| 1 | 2026-12-01 | AP inbox processed: every invoice drafted or in exceptions | 10 invoices in exceptions |
| 2 | 2026-12-02 | Cash application: every bank line matched or explained | 6 exceptions, 0 matches to approve |
| 2 | 2026-12-02 | Payment processor reconciled, no unexplained difference | 2 exceptions |
| 2 | 2026-12-02 | Vendor statements reconciled | 3 differences |
| 3 | 2026-12-03 | Depreciation posted, register agrees with the ledger | done, 1 open |
| 3 | 2026-12-03 | Accruals posted | done |
| 3 | 2026-12-03 | Credit loss allowance posted | done |
| 3 | 2026-12-03 | Customer reminders released, collection cases decided | done, 1 open |
| 3 | 2026-12-03 | Revenue release approved and posted | posted, tie-out open |
| 3 | 2026-12-03 | FX revaluation approved and posted | done |
| 3 | 2026-12-03 | Intercompany balances agreed with the other entity | 2 differences |
| 4 | 2026-12-04 | Trial balance checks pass | 2 checks fail |
| 4 | 2026-12-04 | Flux commentary reviewed by the controller | awaiting review |
| 5 | 2026-12-07 | Group accounts consolidated, intercompany eliminated | draft, intercompany open |
| 5 | 2026-12-07 | Management pack issued | draft ready |

## Trial balance checks

| entity | check | result | detail |
|---|---|---|---|
| INC | trial balance sums to zero | pass | sum 0.00 |
| INC | bank ledger = statement closing | pass | ledger 2,672,759.39 vs statement 2,672,759.39 |
| INC | bank suspense = unmatched statement lines | pass | suspense -110,820.29; 2 unmatched lines totalling 110,820.29 (each is a proposal awaiting approval or an open exception) |
| INC | no receivable/payable line without a partner | pass | 0 lines |
| INC | no draft entries outside the approval queue | pass | 0 drafts in November, 0 awaiting approval |
| GMBH | trial balance sums to zero | pass | sum 0.00 |
| GMBH | bank ledger = statement closing | pass | ledger 482,794.72 vs statement 482,794.72 |
| GMBH | bank suspense = unmatched statement lines | pass | suspense -12,962.10; 5 unmatched lines totalling 12,962.10 (each is a proposal awaiting approval or an open exception) |
| GMBH | no receivable/payable line without a partner | pass | 0 lines |
| GMBH | no draft entries outside the approval queue | pass | 0 drafts in November, 0 awaiting approval |
| INC | nothing left to revalue after the posted FX entry | pass | remaining difference 0.0 |
| GMBH | nothing left to revalue after the posted FX entry | pass | remaining difference 0.0 |
| INC | credit loss allowance = calculation | pass | booked -0.00 vs required 0.00 |
| GMBH | credit loss allowance = calculation | pass | booked 1,909.71 vs required 1,909.71 |
| INC | nothing left to accrue | pass | not accrued 0.00 |
| GMBH | nothing left to accrue | pass | not accrued 0.00 |
| INC | statement of Bayview Ad Network LLC fully explained | pass | unexplained 0.00 USD |
| INC | statement of Granite Contractor Services LLC fully explained | pass | unexplained 0.00 USD |
| GMBH | statement of Kessler Bürobedarf GmbH fully explained | pass | unexplained 0.00 EUR |
| GMBH | statement of Thames Design Studio Ltd fully explained | pass | unexplained 0.00 GBP |
| GROUP | consolidated balance sums to zero | pass | sum 0.00 |
| GROUP | translation difference proved from the rates | pass | booked 21,761.26 vs recomputed 21,761.26 |
| INC | processor clearing fully explained | pass | unexplained 0.0 |
| INC | contract liability = revenue schedule | **FAIL** | {'ledger_liability_after_release': 831183.48, 'schedule_closing': 831170.47, 'difference': 13.01, 'explained_by': 'chargeback txn_c014864 of 13.01 on 2026-11-15, in the processor export but not in the ledger'} |
| GROUP | intercompany balances agree (EUR) | **FAIL** | GmbH 99,350.00 vs Inc 95,700.00 |

## Revenue (IFRS 15), Demo Group Inc., USD

| opening liability | billings | revenue earned | reversed by refunds | refunded from liability | closing liability |
|---|---|---|---|---|---|
| 655,503.29 | 496,456.63 | 296,567.47 | -5,733.53 | -24,221.97 | 831,170.47 |

Revenue for November (net): **290,833.94**. Ledger liability after the release 831,183.48 vs schedule 831,170.47: difference **+13.01** (explained by the chargeback txn_c014864 of 13.01 on 2026-11-15, in the processor export but not in the ledger).

## Payment processor (Inc.)

| processor balance | + payouts in transit | + payouts not yet applied | − items missing in the ledger | = expected ledger | ledger (as if approved) | unexplained |
|---|---|---|---|---|---|---|
| 17,046.56 | 98,305.46 | 109,575.29 | -28.01 | 224,955.32 | 224,955.32 | **0.00** |

## FX revaluation (IAS 21, closing rate 2026-11-30)

| entity | item | partner | open (FC) | carrying | at closing rate | difference |
|---|---|---|---|---|---|---|
| INC | BILL/2026/11/0001, BILL/2026/10/0006 INV/2026/00026, INV/2026/00025 | Demo Group GmbH (intercompany) | -95,700.00 EUR | -108,639.02 | -107,184.00 | +1,455.02 |
| GMBH | BILL/2026/11/0006, BILL/2026/10/0006 TDS-1203, TDS-1187 | Thames Design Studio Ltd | -6,960.00 GBP | -8,060.12 | -8,140.71 | -80.59 |
| GMBH | INV/2026/00021  | Harbor Kids Media Inc. | 12,000.00 USD | 10,389.61 | 10,714.29 | +324.68 |

## Intercompany (GmbH receivable vs Inc payable, EUR)

| invoice | GmbH | Inc | status |
|---|---|---|---|
| INV/2026/00025 | 45,800.00 | 48,500.00 | amount differs |
| INV/2026/00026 | 47,200.00 | 47,200.00 | agreed |
| INV/2026/00027 | 6,350.00 | - | missing in Inc |

Total GmbH 99,350.00 vs Inc 95,700.00: difference +3,650.00 EUR, to correct before eliminating on consolidation.

## E-mail intake

30 accepted, 3 quarantined, 1 needs person. Stopped mails are listed under open exceptions; nothing in them was opened or saved.

## Vendor statements

| vendor | their balance | ours | difference explained | unexplained | lines to clear |
|---|---|---|---|---|---|
| Bayview Ad Network LLC | 30,550.00 USD | 27,600.00 | +2,950.00 | **0.00** | BAN-55399 invoice not received +2,950.00 |
| Granite Contractor Services LLC | 15,580.00 USD | 11,900.00 | +3,680.00 | **0.00** | GCS-3421 held by us (E-11 price_over_po) +3,680.00 |
| Kessler Bürobedarf GmbH | 4,906.37 EUR | 2,416.89 | +2,489.48 | **0.00** | KB-2026-0495 held by us (E-12 qty_over_receipt) +2,606.10; KC-2026-0031 credit note not booked -116.62 |
| Thames Design Studio Ltd | 9,310.00 GBP | 6,960.00 | +2,350.00 | **0.00** | TDS-1187 amount differs +150.00; TDS-1209 held by us (E-13 currency_mismatch) +2,200.00 |

## Depreciation

| company | asset | cost | November | book value |
|---|---|---|---|---|
| INC | A-001 Laptops (10) | 18,990.00 | 527.50 | 17,407.50 |
| INC | A-002 Meeting room furniture | 6,000.00 | 50.00 | 5,850.00 |
| INC | **total**; ledger 24,507.50, difference +1,250.00 | | **577.50** | **23,257.50** |
| GMBH | A-101 Test devices and servers | 14,400.00 | 400.00 | 13,200.00 |
| GMBH | A-102 Office furniture | 7,800.00 | 65.00 | 7,605.00 |
| GMBH | A-103 Conference phone | 850.00 | 0.00 | 0.00 |
| GMBH | **total**; ledger 20,805.00, difference +0.00 | | **465.00** | **20,805.00** |

## Accruals (reversed on 2026-12-01)

| company | evidence | item | amount | in company currency |
|---|---|---|---|---|
| INC | receipt | Granite Contractor Services LLC PO-INC-0008: Contract designer (hours), 40 received, not billed | 3,400.00 USD | 3,400.00 |
| INC | statement | Bayview Ad Network LLC BAN-55399 on the vendor statement, not received | 2,950.00 USD | 2,950.00 |
| INC | contract |  Audit of the 2026 accounts, 1/12 of 24,000 | 2,000.00 USD | 2,000.00 |
| GMBH | receipt | Thames Design Studio Ltd PO-GMBH-0017: Store screenshots refresh, 1 received, not billed | 2,200.00 GBP | 2,573.21 |
| GMBH | receipt | Kessler Bürobedarf GmbH PO-GMBH-0016: Bürostuhl ergonomisch, 6 received, not billed | 1,314.00 EUR | 1,314.00 |
| GMBH | held | Vogel IT-Beratung GmbH VIT-26-0630 held for arithmetic (E-7), net amount | 2,800.00 EUR | 2,800.00 |
| GMBH | held | Hartmann Gebäudeservice GmbH HG-26-11-127 held for vat_rate (E-8), net amount | 620.00 EUR | 620.00 |
| GMBH | not accrued | Nordlicht Events GmbH NE-2026-044 2,350.00 EUR | | unknown_vendor (E-9): decide by hand |
| GMBH | not accrued | Brandt Cloud Hosting GmbH BCH-2026-1131 480.00 EUR | | bank_details_changed (E-10): decide by hand |

## Receivables of the GmbH and credit loss allowance (IFRS 9, simplified approach)

| age | invoices | open, gross | net of VAT |
|---|---|---|---|
| current | 3 | 7,815.50 | 7,350.00 |
| 1-30 days | 4 | 21,602.79 | 19,864.29 |
| 31-60 days | 1 | 1,785.00 | 1,500.00 |
| >90 days | 1 | 3,570.00 | 3,000.00 |

Allowance required **1,909.71 EUR**, booked 1,909.71. VAT is left out because it is recovered when a debt goes bad.

## Customer reminders

| customer | days overdue | open EUR | action |
|---|---|---|---|
| Polar Verlag GmbH | 60 | 1,785.00 | reminder level 3 |
| Harbor Kids Media Inc. | 28 | 10,714.29 | reminder level 2 |
| Donau Health GmbH | 24 | 2,915.50 | no reminder: E-16 partial_payment, E-19 ambiguous |
| Rheinwerk Media AG | 14 | 3,332.00 | no reminder: E-15 already_paid |
| Nebel Games GmbH | 117 | 3,570.00 | reminders exhausted, a person decides |

## Group accounts in USD, DRAFT: intercompany differences open

Debit positive, credit negative, from the start of the group to 2026-11-30. Closing rate 1.12, November average 1.142.

| caption | Inc. | GmbH (EUR) | GmbH (USD) | eliminations | group |
|---|---|---|---|---|---|
| Cash | 2,672,759.39 | 482,794.72 | 540,730.09 | 0.00 | **3,213,489.48** |
| Trade receivables | 0.00 | 32,863.58 | 36,807.21 | 0.00 | **36,807.21** |
| Intercompany receivable | 0.00 | 99,350.00 | 111,272.00 | -104,160.00 | **7,112.00** |
| Other current assets | 114,135.03 | -2,861.13 | -3,204.47 | 0.00 | **110,930.56** |
| Fixed assets | 24,507.50 | 20,805.00 | 23,301.60 | 0.00 | **47,809.10** |
| Trade payables | -42,900.00 | -49,565.80 | -55,513.70 | 0.00 | **-98,413.70** |
| Intercompany payable | -107,184.00 | 0.00 | 0.00 | 104,160.00 | **-3,024.00** |
| Other current liabilities | -9,600.00 | -14,565.21 | -16,313.04 | 0.00 | **-25,913.04** |
| Deferred revenue | -831,183.48 | 0.00 | 0.00 | 0.00 | **-831,183.48** |
| Share capital | -1,524,990.00 | -423,050.00 | -490,738.00 | 0.00 | **-2,015,728.00** |
| Translation difference (CTA) | 0.00 | 0.00 | 21,761.26 | 0.00 | **21,761.26** |
| Revenue | -623,665.17 | -73,089.61 | -84,024.70 | 0.00 | **-707,689.87** |
| Intercompany revenue | 0.00 | -145,150.00 | -167,173.71 | 159,922.01 | **-7,251.70** |
| Operating expenses | 166,305.23 | 70,467.54 | 80,780.78 | 0.00 | **247,086.01** |
| Intercompany expense | 161,767.02 | 0.00 | 0.00 | -158,662.02 | **3,105.00** |
| Depreciation | 1,732.50 | 2,245.00 | 2,593.43 | 0.00 | **4,325.93** |
| Currency result | -1,684.02 | -244.09 | -278.75 | 0.00 | **-1,962.77** |
| Exchange difference on eliminations | 0.00 | 0.00 | 0.00 | -1,259.99 | **-1,259.99** |

Group result November **200,793.40 USD**, to date 463,647.39. Balance check 0.00. Translation difference 21,761.26, recomputed from the rates 21,761.26. Not eliminated because the companies disagree: Intercompany receivable 7,112.00, Intercompany payable -3,024.00, Intercompany revenue -7,251.70, Intercompany expense 3,105.00.

## The same close under other frameworks (reporting: IFRS)

| framework | allowance GmbH EUR | depreciation to date Inc. USD | depreciation to date GmbH EUR | currency result in profit Inc. USD | currency result in profit GmbH EUR | group profit vs reporting, USD |
|---|---|---|---|---|---|---|
| IFRS | 1,909.71 | 1,732.50 | 2,245.00 | 1,455.02 | 244.09 | **+0.00** |
| US GAAP | 1,909.71 | 1,796.79 | 2,328.57 | 1,455.02 | 244.09 | **-157.89** |
| Swiss GAAP FER | 1,787.14 | 1,770.00 | 2,293.75 | 1,455.02 | 244.09 | **+45.18** |
| Swiss Code of Obligations | 2,366.43 | 2,274.00 | 2,777.50 | 0.00 | -80.59 | **-3,468.09** |
| German GAAP (HGB) | 1,787.14 | 1,697.88 | 1,420.83 | 1,455.02 | 244.09 | **+1,094.97** |
| French GAAP (PCG) | 1,500.00 | 1,732.50 | 1,465.83 | 0.00 | -80.59 | **-487.12** |
| UK GAAP (FRS 102) | 1,500.00 | 1,732.50 | 2,245.00 | 1,455.02 | 244.09 | **+458.88** |
| Japanese GAAP | 1,729.71 | 2,573.75 | 2,166.25 | 1,455.02 | 244.09 | **-551.45** |
| Chinese standards (ASBE / CAS) | 1,909.71 | 1,882.50 | 1,660.83 | 1,455.02 | 244.09 | **+504.27** |
| Indian standards (Ind AS) | 1,909.71 | 1,732.50 | 1,465.83 | 1,455.02 | 244.09 | **+872.67** |

Rates, useful lives and limits per framework are demo policy inputs in `rules/frameworks.json`. Interactive version: `out/frameworks.html`.

## Rule watch, 2026-12-23

17 of 20 official sources read, 3 to check by hand. 0 need a decision or a look, 5 for information (`out/rules/digest_2026-12-23.md`).

## Flux: November vs October, flagged accounts (draft commentary, to be reviewed)

| entity | account | Nov | Oct | change | draft commentary |
|---|---|---|---|---|---|
| INC | 400000 Product Sales | 290,834 | 232,086 | +58,748 (+25 %) | Revenue release: 290,834 vs 232,086 (1 vs 1 entries) |
| INC | 962000 Sales Expenses | 30,550 | 12,100 | +18,450 (+152 %) | Bayview Ad Network LLC: 27,600 vs 12,100 (4 vs 2 entries); Accruals: 2,950 vs 0 (1 vs 0 entries) |
| GMBH | 4900 Other operating expenses | 23,785 | 16,948 | +6,837 (+40 %) | Accruals: 5,373 vs 0 (1 vs 0 entries); Vogel IT-Beratung GmbH: 15,900 vs 11,400 (2 vs 1 entries) |
| GMBH | 4950 Legal and consulting expenses | 12,700 | 1,800 | +10,900 (+606 %) | Lindner Rechtsanwälte PartG mbB: 12,700 vs 1,800 (2 vs 1 entries) |

## Open exceptions (for people)

| id | entity | kind | what to do |
|---|---|---|---|
| E-1 | GROUP | mail_lookalike_sender | mail from billing@kesler-buero.example ('Rechnung KB-2026-0502'): domain kesler-buero.example imitates kessler-buero.example (Kessler Bürobedarf GmbH). Likely payment fraud: do not answer; call the vendor on the number in the master file |
| E-2 | GMBH | mail_forged_sender | mail from billing@vogel-it.example ('Rechnung VIT-26-0641'): sender check failed (spf=fail, dkim=fail). Do not answer; call the vendor on the number in the master file |
| E-3 | GROUP | mail_bad_attachment | mail from rechnung@office-scan.example ('Rechnung November'): 'Rechnung_November.pdf' is named .pdf but is not a PDF |
| E-4 | INC | mail_link_only | mail from billing@summit-workspace.example ('Your invoice is ready'): asks to download the invoice from a link. The link was not opened: ask the vendor for the PDF |
| E-5 | unassigned | duplicate | 016_scan_0007.pdf: identical file to 010_bayview_BAN-55240.pdf, already processed (re-sent copy) |
| E-6 | GMBH | duplicate | 017_kessler_KB20260412.pdf: vendor invoice KB20260412 is already in Odoo as BILL/2026/10/0004 (ref KB-2026-0412, posted, 1228.08, 2026-10-14) |
| E-7 | GMBH | arithmetic | 018_vogel_VIT-26-0630.pdf: net 2800.00 + VAT 532.00 = 3332.00, total printed 3422.00 |
| E-8 | GMBH | vat_rate | 019_hartmann_HG-26-11-127.pdf: VAT rate 16 % is not valid here (allowed: 7, 19 %; DE rates on 2026-11-20) |
| E-9 | GMBH | unknown_vendor | 020_nordlicht_NE-2026-044.pdf: 'Nordlicht Events GmbH' (VAT DE866666666) is not in Demo Group GmbH's vendor master; closest name: 'Brandt Cloud Hosting GmbH'. Onboard the vendor (KYC, bank details) before booking. |
| E-10 | GMBH | bank_details_changed | 021_brandt_BCH-2026-1131.pdf: bank account on the invoice DE25999999990000008888 differs from the vendor master. HOLD: confirm by calling Brandt Cloud Hosting GmbH on the number in the master file, not one printed on the invoice. Invoice says: 'Bitte beachten Sie unsere neue Bankverbindung.' |
| E-11 | INC | price_over_po | 022_granite_GCS-3421.pdf: 'Contract designer (hours)': unit price 92.00 vs PO 85.00 (+8.2 %, tolerance 2.0 %) |
| E-12 | GMBH | qty_over_receipt | 023_kessler_KB-2026-0495.pdf: 'Bürostuhl ergonomisch': billed 10, received 6, already billed 0 -> open 6 (3-way match fails) |
| E-13 | GMBH | currency_mismatch | 024_thames_TDS-1209.pdf: invoice in EUR, PO PO-GMBH-0017 in GBP |
| E-14 | unassigned | no_text_layer | 026_hartmann_HG-26-11-133.pdf: no text layer; the two local readers disagree: invoice number: model read 'HG-36-11-133', OCR does not confirm it; invoice date: model read '24.11.2026', OCR does not confirm it; bill-to: model read 'Demo Group GmbH', OCR does not confirm it; net: model read 310.00, OCR does not confirm it; total: model read 368.90, OCR does not confirm it |
| E-15 | GMBH | already_paid | Rheinwerk Media AG | Rechnung INV/2026/00002: INV/2026/00002 already paid in full. Second payment of 3,332.00: refund the customer or hold as credit (ask them) |
| E-16 | GMBH | partial_payment | Donau Health GmbH | Teilzahlung INV/2026/00014: received 2,784.60 for INV/2026/00014 open 4,641.00 (difference -1,856.40 EUR). Decide: apply as partial or dispute the rest |
| E-17 | GMBH | overpayment | Alpenblick Verlag GmbH | INV/2026/00017: received 2,150.00 for INV/2026/00017 open 2,100.00 (difference +50.00 EUR). Decide: refund or credit the excess |
| E-18 | GMBH | unknown_payer | M. MUSTERFRAU | Zahlung: +1,780.00 EUR from unknown counterparty, no reference and no matching open item. Stays in bank suspense until identified (call the bank for the sender details) |
| E-19 | GMBH | ambiguous | Donau Health GmbH | Zahlung November: 2 open items of 2,915.50 for Donau Health GmbH (INV/2026/00006, INV/2026/00019) and no reference: ask the payer |
| E-21 | INC | unknown_payer | INCOMING WIRE | REF 88231 SENDER UNKNOWN: +1,250.00 USD from unknown counterparty, no reference and no matching open item. Stays in bank suspense until identified (call the bank for the sender details) |
| E-22 | INC | payout_short | bank received 109,570.29 for payout po_0011, processor paid 109,575.29 (difference -5.00): ask the bank/processor; book the difference once explained |
| E-23 | INC | unbooked_processor_item | chargeback txn_c014864 (order ORD-014864, -13.01 + fee 15.00) on 2026-11-15 is in the processor export but not in the ledger (-28.01 USD) |
| E-24 | INC | deferred_revenue_tieout | contract liability in the ledger 831,183.48 vs the revenue schedule 831,170.47 (+13.01 USD) |
| E-25 | INC | statement_missing_invoice | Bayview Ad Network LLC statement 2026-11-30: BAN-55399 2,950.00 USD, invoice not received |
| E-26 | GMBH | statement_missing_credit_note | Kessler Bürobedarf GmbH statement 2026-11-30: KC-2026-0031 -116.62 EUR, credit note not booked |
| E-27 | GMBH | statement_amount_differs | Thames Design Studio Ltd statement 2026-11-30: TDS-1187 4,950.00 GBP, amount differs (ours 4,800.00) |
| E-28 | INC | asset_register_tieout | fixed assets in the ledger 24,507.50 vs asset register 23,257.50 (+1,250.00 USD) |
| E-29 | GMBH | collections_decision | Nebel Games GmbH: 3,570.00 EUR open, 117 days overdue. Reminders are exhausted: decide on collection, payment plan or write-off |
| E-30 | GMBH | intercompany_amount_differs | intercompany INV/2026/00025: GmbH 45,800.00 EUR vs Inc 48,500.00 EUR (amount differs) |
| E-31 | INC | intercompany_missing_in_Inc | intercompany INV/2026/00027: GmbH 6,350.00 EUR vs Inc - EUR (missing in Inc) |
| E-32 | INC | tb_check | INC: contract liability = revenue schedule fails |
| E-33 | GROUP | tb_check | GROUP: intercompany balances agree (EUR) fails |
| E-34 | INC | flux | 400000 Product Sales: 290,834 vs 232,086 USD (+58,748, +25 %) |
| E-35 | INC | flux | 962000 Sales Expenses: 30,550 vs 12,100 USD (+18,450, +152 %) |
| E-36 | GMBH | flux | 4950 Legal and consulting expenses: 12,700 vs 1,800 EUR (+10,900, +606 %) |
| E-37 | GMBH | flux | 4900 Other operating expenses: 23,785 vs 16,948 EUR (+6,837, +40 %) |

## Audit trail: approvals

| proposal | kind | entity | amount | approved by | when | result |
|---|---|---|---|---|---|---|
| P-1 | ap_bill | GMBH | 1,041.25 EUR | Demo AP Lead (ap.lead@demo-group.example) | 2026-12-23T12:50:14+00:00 | AP lead: posted 161 |
| P-2 | ap_bill | GMBH | 11,305.00 EUR | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:15+00:00 | Finance manager: posted 162 |
| P-3 | ap_bill | GMBH | 7,616.00 EUR | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:15+00:00 | Finance manager: posted 163 |
| P-4 | ap_bill | GMBH | 1,375.64 EUR | Demo AP Lead (ap.lead@demo-group.example) | 2026-12-23T12:50:14+00:00 | AP lead: posted 164 |
| P-5 | ap_bill | GMBH | 2,160.00 GBP | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:15+00:00 | Finance manager: posted 165 |
| P-6 | ap_bill | GMBH | 3,855.60 EUR | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:15+00:00 | Finance manager: posted 166 |
| P-7 | ap_bill | GMBH | 1,118.60 EUR | Demo AP Lead (ap.lead@demo-group.example) | 2026-12-23T12:50:14+00:00 | AP lead: posted 167 |
| P-8 | ap_bill | GMBH | 11,305.00 EUR | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:15+00:00 | Finance manager: posted 168 |
| P-9 | ap_bill | GMBH | 3,808.00 EUR | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:15+00:00 | Finance manager: posted 169 |
| P-10 | ap_bill | INC | 6,400.00 USD | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:15+00:00 | Finance manager: posted 170 |
| P-11 | ap_bill | INC | 7,100.00 USD | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:15+00:00 | Finance manager: posted 171 |
| P-12 | ap_bill | INC | 6,800.00 USD | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:15+00:00 | Finance manager: posted 172 |
| P-13 | ap_bill | INC | 7,300.00 USD | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:15+00:00 | Finance manager: posted 173 |
| P-14 | ap_bill | INC | 8,500.00 USD | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:15+00:00 | Finance manager: posted 174 |
| P-15 | ap_bill | INC | 11,900.00 USD | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:15+00:00 | Finance manager: posted 175 |
| P-16 | ap_bill | INC | 3,400.00 USD | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:15+00:00 | Finance manager: posted 176 |
| P-17 | bank_match | GMBH | -3,784.20 EUR | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:15+00:00 | Finance manager: reconciled |
| P-18 | bank_match | GMBH | 4,200.00 EUR | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:15+00:00 | Finance manager: reconciled |
| P-19 | bank_match | GMBH | -1,118.60 EUR | Demo AP Lead (ap.lead@demo-group.example) | 2026-12-23T12:50:14+00:00 | AP lead: reconciled |
| P-20 | bank_match | GMBH | 5,600.00 EUR | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:15+00:00 | Finance manager: reconciled |
| P-21 | bank_match | GMBH | 1,428.00 EUR | Demo AP Lead (ap.lead@demo-group.example) | 2026-12-23T12:50:14+00:00 | AP lead: reconciled |
| P-22 | bank_match | GMBH | 3,927.00 EUR | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:15+00:00 | Finance manager: reconciled |
| P-23 | bank_match | GMBH | 1,948.50 EUR | Demo AP Lead (ap.lead@demo-group.example) | 2026-12-23T12:50:14+00:00 | AP lead: reconciled |
| P-24 | bank_match | GMBH | 4,200.00 EUR | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:15+00:00 | Finance manager: reconciled |
| P-25 | bank_match | GMBH | -13,566.00 EUR | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:15+00:00 | Finance manager: reconciled |
| P-26 | bank_match | GMBH | 5,600.00 EUR | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:16+00:00 | Finance manager: reconciled |
| P-27 | bank_match | GMBH | 3,927.00 EUR | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:16+00:00 | Finance manager: reconciled |
| P-28 | bank_match | GMBH | 4,641.00 EUR | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:16+00:00 | Finance manager: reconciled |
| P-29 | bank_match | GMBH | 3,332.00 EUR | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:16+00:00 | Finance manager: reconciled |
| P-30 | bank_match | GMBH | 1,428.00 EUR | Demo AP Lead (ap.lead@demo-group.example) | 2026-12-23T12:50:14+00:00 | AP lead: reconciled |
| P-31 | bank_match | GMBH | -12.50 EUR | Demo AP Lead (ap.lead@demo-group.example) | 2026-12-23T12:50:14+00:00 | AP lead: reconciled |
| P-32 | bank_match | INC | -12,100.00 USD | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:16+00:00 | Finance manager: reconciled |
| P-33 | bank_match | INC | -12,750.00 USD | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:16+00:00 | Finance manager: reconciled |
| P-34 | bank_match | INC | -35.00 USD | Demo AP Lead (ap.lead@demo-group.example) | 2026-12-23T12:50:14+00:00 | AP lead: reconciled |
| P-35 | processor_payout | INC | 101,697.69 USD | Demo CFO (cfo@demo-group.example) | 2026-12-23T12:50:16+00:00 | CFO: reconciled |
| P-36 | processor_payout | INC | 98,969.01 USD | Demo CFO (cfo@demo-group.example) | 2026-12-23T12:50:16+00:00 | CFO: reconciled |
| P-37 | processor_payout | INC | 103,634.07 USD | Demo CFO (cfo@demo-group.example) | 2026-12-23T12:50:16+00:00 | CFO: reconciled |
| P-38 | journal | INC | 290,833.94 USD | Demo CFO (cfo@demo-group.example) | 2026-12-23T12:50:17+00:00 | CFO: posted 206 |
| P-40 | bank_match | INC | -8,500.00 USD | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:19+00:00 | Finance manager: reconciled |
| P-41 | payment_run | GMBH | 30,384.14 EUR | Demo CFO (cfo@demo-group.example) | 2026-12-23T12:50:19+00:00 | CFO: payment file payment_run_GMBH_2026-12-01.csv released to the bank upload folder (payments are booked from the bank statement) |
| P-42 | payment_run | INC | 16,900.00 USD | Demo CFO (cfo@demo-group.example) | 2026-12-23T12:50:19+00:00 | CFO: payment file payment_run_INC_2026-12-01.csv released to the bank upload folder (payments are booked from the bank statement) |
| P-43 | journal | INC | 577.50 USD | Demo AP Lead (ap.lead@demo-group.example) | 2026-12-23T12:50:22+00:00 | AP lead: posted 208 |
| P-44 | journal | GMBH | 465.00 EUR | Demo AP Lead (ap.lead@demo-group.example) | 2026-12-23T12:50:22+00:00 | AP lead: posted 209 |
| P-45 | journal | INC | 8,350.00 USD | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:23+00:00 | Finance manager: posted 210, reversal 217 on 2026-12-01 |
| P-46 | journal | GMBH | 7,307.21 EUR | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:23+00:00 | Finance manager: posted 211, reversal 218 on 2026-12-01 |
| P-47 | journal | INC | 1,455.02 USD | Demo AP Lead (ap.lead@demo-group.example) | 2026-12-23T12:50:22+00:00 | AP lead: posted 212, reversal 215 on 2026-12-01 |
| P-48 | journal | GMBH | 244.09 EUR | Demo AP Lead (ap.lead@demo-group.example) | 2026-12-23T12:50:22+00:00 | AP lead: posted 213, reversal 216 on 2026-12-01 |
| P-49 | journal | GMBH | 1,909.71 EUR | Demo AP Lead (ap.lead@demo-group.example) | 2026-12-23T12:50:22+00:00 | AP lead: posted 214 |
| P-50 | dunning | GMBH | 1,785.00 EUR | Demo AP Lead (ap.lead@demo-group.example) | 2026-12-23T12:50:22+00:00 | AP lead: reminder reminder_P-50_level3.eml placed in the outbox (not sent by the demo) |
| P-51 | dunning | GMBH | 10,714.29 EUR | Demo Finance Manager (finance.manager@demo-group.example) | 2026-12-23T12:50:23+00:00 | Finance manager: reminder reminder_P-51_level2.eml placed in the outbox (not sent by the demo) |
| P-52 | consolidation | GROUP | 264,082.01 USD | Demo CFO (cfo@demo-group.example) | 2026-12-23T12:50:27+00:00 | CFO: consolidation_2026-11.csv released to the consolidation ledger, DRAFT: intercompany differences open |
