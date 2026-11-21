# Run it in two commands

Tested from a clean unzip with a fresh virtualenv and a worker called Batman.

---

## Command 1 — once per machine

```bash
python3 run.py setup
```

That creates a private `.venv`, installs the six dependencies and runs the
22-point self-check. You want to see **`22 passed, 0 failed`**. Takes a couple of
minutes the first time; every run after that skips straight to work.

## Command 2 — once per worker

```bash
python3 run.py report --worker "Batman" --loan 12000 --tenure 45 \
    --applied-on 2026-11-05 --statements batman/ --payout-slips batman/payouts.pdf
```

Out come two PDFs in `out/reports/`:

- `GigWala_Report.pdf` — the evidence pack
- `GigWala_Why_Your_Grades.pdf` — why Batman got his C and E grades

That is it. Two commands.

---

## The folder

```
batman/
  aug2026.pdf      bank statement, August
  sep2026.pdf      bank statement, September
  oct2026.pdf      bank statement, October
  payouts.pdf      payout slips from each app, same three months
```

`--statements batman/` reads every PDF in the folder. The payout file is picked
out automatically because you also name it with `--payout-slips`, so it is never
double-counted as a bank statement.

**Both kinds of document are needed.** Bank statements show the money arriving.
Payout slips prove who sent it. Without the slips the report still generates, but
income stays unverified and the worker routes to manual review — that is the
engine being honest, not broken.

## The flags

| flag | meaning |
|---|---|
| `--worker` | any label; it appears on the report |
| `--loan` | amount requested, in rupees |
| `--tenure` | repayment period in days |
| `--applied-on` | **the date the loan was requested** — the 3-month window counts back from it |
| `--statements` | folder of bank statements |
| `--payout-slips` | the payout slips file |
| `--out` | where the PDFs go (default `out/reports`) |
| `--salt` | keep it constant per deployment; it is what makes the worker hashes reproducible |

---

## When it refuses

It fails loudly and names the file. Every message is actionable.

| message | meaning | fix |
|---|---|---|
| `statements do not cover the required window` | the months are not the three before the application date | fetch the missing month; the message names the dates |
| `statements do not chain; transactions are missing` | August closes at a different balance than September opens | a month is missing, or the wrong account |
| a file never prints `RECONCILED` | the parse lost rows | send me that one statement and I will certify the format |
| `input is missing featureset columns` | you pointed it at a CSV of features, not a statement | use `python -m gigwala_engine assess --input features.csv` |
| `Could not install packages … --user` | `PIP_USER` is set on this machine | `unset PIP_USER` (Windows: `set PIP_USER=`) then run command 1 again |

## Two things that will bite you

1. **`--applied-on` is not today's date.** It is when the loan was requested. Get it
   wrong and the engine either refuses the coverage or assesses the wrong period.
2. **Keep the salt the same.** It is the only thing between a worker id and a
   reversible identifier. Rotate it deliberately — rotating it invalidates every
   hash already written to the ledger.

## Nothing calls the internet at run time

No API keys, no cloud, no telemetry. Statements stay on the machine you run it on,
which is what keeps this inside your DPDP boundary.

---

## If you prefer the long form

Every command above has a direct equivalent if you want to control the
environment yourself:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python scripts/verify.py
python scripts/make_report.py --worker "Batman" --loan 12000 --tenure 45 \
    --applied-on 2026-11-05 --statements batman/ --payout-slips batman/payouts.pdf
```

Same work, more typing. `run.py` only wraps these four steps.
