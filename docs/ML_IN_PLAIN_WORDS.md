# The ML model, in plain words

No maths in this document. If you want the maths, it is in `ML_DESIGN.md`.

---

## What it is

A small scoring model that looks at fourteen things about a worker's earnings and
outputs one number between 0 and 100: roughly, "how risky does this look".

It is a **scorecard**, the same kind of model a bank has used for decades. Each
fact about the worker is sorted into a bucket ("income is between ₹15,000 and
₹20,000"), each bucket gets a weight, and the weights are added up. Every bucket
and every weight is written down in a file you can open and read.

## What it is not

**It is not trained on real people who repaid or did not repay.** No such data
exists in this project yet. Instead it was trained on a simulation: we invented
1,000 workers, let their earnings rise and fall for twelve months, added a few bad
weeks and unexpected bills, and marked who ran out of money.

So the number means: **"how likely is my simulation to flag this worker?"**

It does not mean: **"how likely is this person to repay?"**

Those are different questions. Only the second one is credit risk.

## Why we built it anyway

Because the machine around the model — the label definition, the data assembly,
the split by time, the calibration check, the stability check, the model card —
takes real work, and all of it is now done and tested. When real repayment
outcomes arrive, four lines change and the rest stays.

It also gave us an honest surprise: the model flagged four of its own inputs as
**suspiciously predictive** (IV above 0.5). That is the model telling us it is
partly recovering the simulator's own arithmetic. The tool caught its own
weakness, which is what a good diagnostic should do.

## How it protects you from being misled

Three locks, all in code:

1. **Training is blocked on a fake label.** The code refuses to train unless
   someone explicitly writes `allow_synthetic=True`. Nobody does that by accident.
2. **Scoring is blocked too.** Asking the model for a probability raises an error
   unless the same flag is set, so a simulated number cannot leak into a report.
3. **Every output says where it came from.** The number travels with its
   provenance, and the model card repeats it in the first line.

## What it says about one worker

It never returns a bare number. It returns the three things that moved the number
most, in sentences:

> Model output: 1% (provenance: simulated).
> What moved it most:
> - what is left once essentials are paid lowers the risk
> - how much of the income is confirmed lowers the risk
> - how much the weekly earnings move about lowers the risk

A credit officer can read that out loud to an auditor. That is the whole reason
we used a scorecard instead of a black box.

## What would make it real

1. Loans actually disbursed.
2. Repayment actually observed over six to twelve months.
3. The lender signing off on what counts as a "bad" outcome.

Then the same code trains on real data, the four locks stop mattering, and the
number starts meaning what everyone assumes it already means.

## Where it lives

| file | what it does |
|---|---|
| `gigwala_ml/labels.py` | defines what a "bad outcome" is, and simulates one |
| `gigwala_ml/model.py` | the scorecard, and the training lock |
| `gigwala_ml/predict.py` | scoring, the scoring lock, and the plain explanations |
| `gigwala_ml/evaluate.py` | AUC, Gini, KS, calibration, stability |
| `gigwala_ml/model_card.py` | the one-page summary a lender reads |

Run it with `python scripts/train_ml.py`. It writes a model card you can hand to
someone without a data background.
