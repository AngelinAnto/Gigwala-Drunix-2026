# GigWala statement analyzer

Turns a gig worker's bank and platform statements into the 63-column Layer B row the engine consumes.

**Status:** working, with synthetic fixtures for four input shapes. Each real bank format needs one fixture that reconciles before it is certified.

---

## 1. Why this exists, and the trap in it

The engine does not read statements. It reads 63 pre-computed features. This package is the missing stage between them.

There is a trap worth naming before any code: **a bank statement cannot produce verified income.** The V2.1 rule is that a narration classified by a rule is `PROBABLE` at best. Only the paying platform's own record is `INDEPENDENTLY_VERIFIED`. So a statement analyzer that reads only bank statements will produce income the engine refuses to count — every worker lands on "no verified income → manual review".

The demo shows exactly that, and then shows the fix.

## 2. The design: one canonical record, and a reconciliation that refuses

```
bank CSV / XLSX / PDF ─┐
                       ├─► canonical Transaction ─► reconcile ─► classify ─► aggregate ─► 63 columns
platform statement ────┘
```

**The canonical record** (`canonical.Transaction`) matches the Layer A schema field for field, so the output can be dropped into the existing V2.1 pipeline later if you prefer that path.

**Reconciliation is the core, not a check.** For every statement:

```
opening balance + Σ credits − Σ debits  ==  closing balance
```

If it does not tie within one rupee, the parser lost or duplicated rows and every feature built on top is wrong. So the analyzer raises rather than scoring:

```
f.csv: MISMATCH - parse is incomplete or duplicated: gap of 4,120.00.
Refusing to build features from an unreconciled parse.
```

A second, independent check walks the running balance after every transaction. Both must pass.

## 3. What it reads

| format | how | notes |
|---|---|---|
| CSV / TXT | alias-based column mapping | any delimiter; title rows above the header are skipped |
| XLSX | first sheet, values only | `.xls` is rejected with a message to re-export |
| PDF | text layer, line by line | **scanned statements need OCR first** — there is no text layer to parse |

**Column mapping, not column position.** Every bank names things differently:

```
Date / Txn Date / Value Date / Posting Date
Narration / Transaction Remarks / Particulars / Description
Withdrawal Amt / Debit / Dr
Deposit Amt / Credit / Cr
Closing Balance / Balance / Running Balance
```

**Direction comes from the balance delta, not from a Dr/Cr column.** If the balance rose, the line was a credit. This survives PDFs where column positions collapse, and it is self-proving: reconciliation fails if it was wrong.

## 4. Evidence tiers are enforced in code

`classify.evidence_tier()` is where the V2.1 rule lives:

| source | income category | tier |
|---|---|---|
| `PLATFORM_STATEMENT` | platform payout, tip, customer payment | **INDEPENDENTLY_VERIFIED** |
| `UPI_EXPORT` | same | WORKER_CONFIRMED |
| `BANK_STATEMENT` | same | **PROBABLE** — the payer did not attest it |
| any | loan disbursement, refund, family transfer | never income |

Nobody has to remember this. The tier is assigned at parse time and travels with the transaction into the aggregation.

## 5. Classification

Fifteen MECE categories, matched by rule with a confidence score:

| narration | category |
|---|---|
| `IMPS/CR/PLAT_SWIGGY_SETTLEMENT/REF_XXXX` | PLATFORM_PAYOUT (0.95) |
| `UPI/CR/CUSTOMER_TIP` | TIP (0.85) |
| `NEFT/CR/NBFC_MICROLOAN_DISB` | LOAN_DISBURSEMENT (0.92) — **not income** |
| `NACH DR BAJAJ FIN EMI` | DEBT_REPAYMENT (0.90) |
| `UPI/DR/HPCL_FUEL` | WORK_EXPENSE (0.85) |
| `UPI/DR/BIGBASKET_KIRANA` | HOUSEHOLD_SPEND (0.80) |
| anything unmatched | UNCLASSIFIED (0.30) |

An unmatched line is never guessed into an income category. It lands in `unclassified_*` and shows up in `unknown_transaction_share_90d`, which the engine uses to flag the file.

Narrations are normalised before matching: `CUSTOMER_TIP` has no word boundary before `TIP`, so separators become spaces once, for every rule.

## 6. Redaction

Before a narration is stored:

- account numbers (9–18 digits) → `[ACCT]`
- IFSC → `[IFSC]`
- phone numbers → `[PHONE]`
- UPI handles → `[UPI]`
- card numbers → `[CARD]`
- references (REF/RRN/UTR/TXN) → `[REF]`

What survives is the shape the classifier needs: `IMPS/CR/PLAT_SWIGGY_SETTLEMENT/[REF]`. Account numbers become stable pseudonyms (`TOK_8F3A1C9D2E4B`), so the same account maps to the same token across files without the number being recoverable.

## 7. Cross-source double counting

The same settlement appears in the bank statement **and** the platform payout statement. Counting both doubles income — in the demo, 44 settlements.

`drop_bank_lines_covered_by_platform()` removes bank credits that match a platform line on `(date, amount, platform)`. It runs before aggregation and reports how many it dropped, so the number is visible rather than silent.

## 8. Aggregation to the 63 columns

| group | fields |
|---|---|
| income by tier | `verified_*` / `worker_confirmed_*` / `probable_*` × platform, customer payment, tips, other work × 30d and 90d |
| non-income | `non_income_credits_90d` (loan disbursement + refund + inward family transfer) |
| unclassified | `unclassified_work_credits_90d`, `unclassified_other_credits_90d` |
| outflows | `verified_work_expenses_30d`, `observed_essential_household_spend_30d`, `verified_debt_repayments_30d` |
| activity | `active_income_days_30d`, `active_weeks_90d`, `weekly_income_mean/std/cv_90d`, `max_income_gap_days_90d` |
| concentration | `top_platform_income_share_90d` |
| quality | `income_verification_rate_90d`, `transaction_verification_rate_90d`, `unknown_transaction_share_90d`, `months_of_history`, `data_quality_flag` |

**A field that cannot be measured is left blank**, which the engine reads as unknown. Never a zero — a zero would look like evidence.

Outflows are not downgraded the way income is: a debit in the statement *is* the record. Only inferred income needs attestation.

## 9. What the demo shows

`python scripts/statement_demo.py` builds four fixtures and runs each end to end.

| case | reconcile | verification | grade | routing |
|---|---|---|---|---|
| Bank CSV, Debit/Credit columns | RECONCILED, gap 0.00 | 0% | E4 | manual review |
| Bank CSV, signed Amount column | RECONCILED, gap 0.00 | 0% | E4 | manual review |
| Bank PDF | RECONCILED, gap 0.00 | 0% | E4 | manual review |
| Bank + platform statement | RECONCILED, gap 0.00 | **96%** | E2 | to lender |

All three bank-only paths produce identical numbers from three different layouts, because they all reduce to the same canonical record. And all three fail to produce verified income, which is the rule working, not a bug.

## 9b. The 3-month rule

GigWala needs the **three months before the date the loan was requested**, not
whatever happens to have been uploaded. The window is anchored to the application:

```
window_end   = application date
window_start = application date − 3 calendar months
```

So a loan requested on **5 Nov 2026** needs statements covering **5 Aug – 5 Nov
2026** (93 days). The aggregator then computes every feature on that window, not on
the span of the files — which is the difference between "we assessed what arrived"
and "we assessed the right period".

Short or stale coverage is refused, with the exact dates named:

```
statements do not cover the required window. 20 days missing at the end
(need 2026-11-20, have 2026-10-31). GigWala needs 3 months before 2026-11-20
(2026-08-20 to 2026-11-20, 93 days), counted back from the date the loan was
requested.
```

That message is written to be actionable: a worker who sees it knows which month
to go and fetch.

**One assumption to ratify.** Banks issue statements after month end, so a file
ending a few days before the application date is normal. The tolerance is **7 days**
(`DEFAULT_TOLERANCE_DAYS`). That is a guess about bank behaviour, not a measured
figure; the lender may want it tighter or looser.

## 10. Certifying a bank

A parser is certified for a format when **one real statement from that bank reconciles to the rupee**. That is the only test that matters, and it cannot be done from synthetic data.

### Certified formats

| format | fixtures | result |
|---|---|---|
| Text-layer PDF, 6-column grid, cell-per-line extraction | `gig_worker_statement_{aug,sep,oct}2026.pdf` | **CERTIFIED** 21 Nov 2026 |

That statement (Sample Bank of Bharat, Oct 2026, 42 transactions) parses to:

| measure | statement says | parser produced |
|---|---|---|
| opening balance | 8,400.00 | 8,400.00 |
| total deposits | 27,855.00 | 27,855.00 |
| total withdrawals | 23,779.00 | 23,779.00 |
| closing balance | 12,476.00 | 12,476.00 |
| reconciliation gap | — | **0.00** |
| running balance consistent | — | yes |

It took two parser changes to get there, both now permanent:

1. **Table extraction before line extraction.** That PDF puts every cell on its own
   line, so the line parser saw a date followed by nothing. `page.extract_tables()`
   rebuilds the grid, and `_statement_from_rows` handles it like any CSV.
2. **Dated opening/closing balance rows.** `01-10-2026 | Opening Balance | | | 8,400.00`
   is a dated row that is not a transaction. Counting it would have double-counted
   the first credit.

The statement also forced three classification additions: generic platform ids
(`PLAT_GENERIC_RIDE` for `IMPS-RIDEAPP DRIVER SETTLEMENT`, `PLAT_GENERIC_FOOD` for
`NEFT-FOODAPP PARTNER PAYOUT`), meal and telecom merchants, and chit-fund
contributions as `OTHER_DEBIT` rather than debt.

**What one month proves:** a single statement routes to manual review. The
aggregator flags `INSUFFICIENT_HISTORY` and the engine returns grade E4 with no GAI,
because a 31-day window cannot support a 90-day assessment.

### Three months, chained

With August, September and October for the same account, `combine()` chains them
into one continuous ledger. The chain is only trusted because each month's opening
balance equals the previous month's closing balance:

| month | opening | deposits | withdrawals | closing | reconcile |
|---|---|---|---|---|---|
| Aug 2026 | 6,638.00 | 22,050.00 | 21,429.00 | 7,259.00 | gap 0.00 |
| Sep 2026 | 7,259.00 | 26,200.00 | 25,059.00 | 8,400.00 | gap 0.00 |
| Oct 2026 | 8,400.00 | 27,855.00 | 23,779.00 | 12,476.00 | gap 0.00 |
| **merged** | **6,638.00** | **76,105.00** | **70,267.00** | **12,476.00** | **gap 0.00** |

A break in that chain means transactions are missing between the files, so
`combine()` raises rather than building features over a hole.

What the merged ledger changes, and what it does not:

| measure | one month | three months |
|---|---|---|
| months of history | 1.0 → `INSUFFICIENT_HISTORY` | **3.03** → flag cleared |
| income verification | 0% | **0%** — unchanged |
| evidence grade | E4 | **E4** — unchanged |
| routing | manual review | **manual review** — unchanged |

The history blocker is gone. The verification blocker is not, because three bank
statements still cannot attest income. **That is the platform payout statement's
job, and it is the one file still missing.**

Two aggregator details the merged ledger exposed:

- A ₹180 cancelled-trip refund is a credit but not earnings; it lands in
  `non_income_credits_90d` and is excluded from assessable income.
- A rider's raincoat (₹550) and helmet (₹1,500) are work equipment, and platform
  penalties and fee adjustments are a cost of doing the work. All were
  `OTHER_DEBIT` until the vocabulary was extended; the unclassified share fell
  from 7.9% to 3.2%.

To certify the next bank:

1. Take one redacted statement (one worker, one month is enough).
2. Run `parse()` then `reconcile()`.
3. If it reconciles, add it to `tests/fixtures/` as a regression case.
4. If it does not, the gap tells you what the parser missed — usually a multi-line narration, a page-break row, or an amount column that merged with the balance.

Until a bank is certified, treat its output as unverified.

## 11. What this does not do

- **No OCR.** A scanned or photographed statement has no text layer. It needs a separate OCR step before this package can see it.
- **No account aggregator integration.** An AA-based provider hands you structured transactions and skips most of this work. That is the better path if it is available.
- **No credit-bureau or employer data.** Only what is in the statements.
- **It cannot decide anything.** The output is the 63-column row; the engine turns that into an evidence pack; the bank or NBFC decides.
