# GigWala Assessment Engine — design note

**Status:** working prototype, validated against synthetic labels only.
**Audience:** GigWala build team and the lender partner's credit team.
**What it produces:** an evidence pack for a credit officer. The bank or NBFC
makes every lending decision.

---

## 1. The constraint that drives the design

The lender must be able to verify later that an assessment was produced from
data it never received, on a ledger nobody can edit. That rules out putting
transactions on-chain and rules out putting the feature vector there too.

So the ledger holds a **digest**, not the data:

```
off-chain                                    on-chain (AssessmentRegistry)
─────────                                    ────────────────────────────
Layer A transactions                          assessmentId
Layer B features (63 cols)                    workerHash      = sha256(salt || worker_id)
derived metrics (recomputed)                  featureDigest   = sha256(canonical JSON of features)
reason-code text                              modelVersion / policyVersion / featureSetVersion
                                              capacityBand, evidenceGrade, routing, reasonCodes
                                              requestedLoanPaise, created_at, assessorMSP
```

The lender can re-check the digest against the feature set it is given under the
data-sharing agreement, without the ledger ever holding the vector. The trade-off
is explicit: **the lender cannot re-derive the features from the ledger alone.**
That is the price of minimisation, and it is the right price here.

## 2. The engine's contract with your pipeline

The engine consumes the V2 Layer B feature set (63 columns) and nothing else. It
**recomputes** every ratio it scores rather than trusting a pre-computed
`derived_*` column, so a change upstream cannot silently move an assessment.
`layer_b_schema.json` is generated from your V2 data dictionary; a renamed or
dropped column is a hard failure at ingest, not a silent zero.

Synthetic label columns (`synthetic_stress_index_0_100`, `synthetic_risk_tier`,
`synthetic_tier_primary_drivers`, `synthetic_label_provenance`) are blocked from
the scoring path by `schema.assert_no_leakage`, and a test asserts it.

## 3. What it computes

### 3.1 Conservative income basis

Assessable income counts **only `INDEPENDENTLY_VERIFIED` streams**:

```
income_30d = verified_platform + verified_customer_payment + verified_tips + other_verified_work  (30d)
income_90d = the same four, 90d
conservative_monthly = min(income_30d, income_90d / 3)
```

Taking the weaker of the two means one spike month cannot carry the assessment.
Worker-confirmed and probable streams never count. When `conservative_monthly` is
zero the worker is **not scored** — the pack says so and routes to a human.

### 3.2 Four pillars → GigWala Assessment Index (GAI, 0–100)

| pillar | weight | inputs | what a low score means |
|---|---|---|---|
| earnings capacity | 0.30 | loan-to-monthly-income ratio | the ask is large against verified income |
| income regularity | 0.25 | active days/30 (0.40), weekly CV (0.35), longest gap (0.25) | earnings arrive unevenly, with dry spells |
| stability & concentration | 0.15 | top-platform share (0.40), months of history (0.35), active weeks (0.25) | one platform, short history |
| commitment capacity | 0.30 | obligation ratio (0.45), post-loan buffer (0.55) | little left after essentials and existing debt |

Each sub-metric maps through a piecewise-linear knot table (`scorecard.py`).
Those knots are policy choices, not findings, and they are in one file so a
credit committee can argue with them.

A pillar whose inputs are missing scores `None`; the composite renormalises over
the pillars that do have evidence. **If more than half the weight is missing, the
GAI is `None`** and the pack routes to manual review rather than inventing a
number.

### 3.3 Two axes, not one verdict

A single score hides the difference between "can service it" and "we can't see
enough". The engine reports both:

- **capacity band** — from the affordability model: `C1_STRONG`, `C2_ADEQUATE`,
  `C3_TIGHT`, `C4_STRETCHED`, `C5_NOT_SERVICEABLE`
- **evidence grade** — how much the data supports the read: `E1` strong, `E2`
  adequate, `E3` weak, `E4` insufficient

Routing follows from the pair, and none of the four routing values is a lending
outcome:

| routing | when | n (1,000 workers) |
|---|---|---|
| `PROCEED_TO_LENDER_UNDERWRITING` | `COMPLETE` coverage, grade E1/E2 | 708 |
| `MANUAL_REVIEW_RECOMMENDED` | `COMPLETE` coverage, grade E3 | 27 |
| `MANUAL_REVIEW_REQUIRED_DATA_QUALITY` | any non-`COMPLETE` flag — no exceptions | 265 |
| `INSUFFICIENT_EVIDENCE_MANUAL_REVIEW` | no verified income, or grade E4 | 0 |

The third row mirrors your V2.1 gating, which already routes 100% of non-COMPLETE
profiles to a human. The engine keeps that rule rather than second-guessing it.

### 3.4 Affordability

```
essential_outflow   = observed_essential_household_spend × attribution + verified_work_expenses
disposable          = conservative_monthly − essential_outflow − verified_debt_repayments
buffer_reserve      = conservative_monthly × min_buffer_share_of_income
headroom            = disposable − buffer_reserve
dti_capacity        = conservative_monthly × dti_ceiling − existing_obligations
max_instalment      = max(0, min(headroom, dti_capacity))
proposed_instalment = requested_loan × 30 / tenure_days        (principal only)
coverage_ratio      = max_instalment / proposed_instalment
```

Band from `coverage_ratio`: ≥1.5 C1, ≥1.0 C2, ≥0.7 C3, ≥0.4 C4, else C5.

### Household spend attribution: a sourced range, not a guess

Layer B carries *household* essential spend, not this worker's share. The true
share depends on how many household members earn, which Layer B does not carry.
So the engine prices both bounds and reports the range:

| bound | value | where it comes from |
|---|---|---|
| sole earner (conservative, **headline**) | 1.000 | policy default: charge the household's whole essential spend to this worker |
| per capita (optimistic) | 0.328 | HCES 2023-24, `scripts/derive_hces_attribution.py` |

The per-capita bound is derived, not chosen. From 261,953 HCES households:

- median household size **4**, mean 4.22
- median monthly household consumption **₹7,139**, per capita **₹1,843**
- multiplier-weighted median of `1 / household size` = **0.3277**

A useful cross-check fell out of this: Layer B's `observed_essential_household_spend`
has a median of ₹7,877 against HCES's ₹7,139 — the same order of magnitude, so
that feature is behaving plausibly.

Both bounds are reported and the headline stays conservative, because
overstating capacity is the worse error. The width is not small:

| view | C1 | C2 | C3 | C4 | C5 |
|---|---|---|---|---|---|
| sole earner (headline) | 228 | 74 | 57 | 80 | 561 |
| per capita | 354 | 112 | 88 | 90 | 356 |

**346 workers (34.6%) change band between the two ends**, and 205 of the 561
`C5_NOT_SERVICEABLE` workers become serviceable under per-capita attribution.
Each affected pack carries `BAND_SENSITIVE_TO_HOUSEHOLD_ATTRIBUTION` and a
`HOUSEHOLD_ATTRIBUTION_SENSITIVE` reason code, so the uncertainty travels with
the evidence rather than sitting in a footnote.

**Still open:** the *true* per-worker share. What would settle it is household
composition — or a count of earners — as an explicit Layer B field. Until then
this is a range, and the range is the honest answer.

### 3.5 Income-linked repayment

Percentage-of-inflow deduction against a schedule cap, remainder carried as
tenure extension rather than capitalised arrears:

- deduction each week = `min(cap × that week's inflow, outstanding)`
- zero-income week → zero deduction, tenure extends, no penalty accrual
- principal only: interest, fees and taxes are applied by the lender outside this
  schedule
- four scenarios are always reported: base, 60% inflow, 25% inflow, 140% inflow
- a dry spell that outlasts `max_tenure_extension_weeks` has **no resolution in
  this schedule** — the failure path is a policy decision we have not taken

The debit mandate and its execution stay with the regulated payment system. The
ledger records the obligation and its settlement, never the debit authority.

## 4. Privacy and determinism, as enforced

| rule | where it is enforced |
|---|---|
| no worker identifier on-chain | `to_payload()` has a closed key set; test asserts the id never appears |
| hashes are salted | `digest.worker_hash` raises without a salt; salt lives off-chain |
| no raw identifiers in events | event carries `assessmentId`, `workerHash`, `featureDigest`, band, grade, routing |
| unknown fields rejected | `DisallowUnknownFields` in the contract — a `workerId` is a hard error |
| determinism (Python) | canonical JSON: sorted keys, floats quantised to 6dp; no clock, no randomness in the scoring path |
| determinism (Go) | no `time.Now`, `math/rand`, `net/http`, `os.Getenv` in the contract; flags and codes sorted before write; money as integer paise |
| client-supplied time | `createdAt` / `decidedAt` validated, never read from the node |
| separation of duties | the assessor MSP cannot anchor the lender's decision reference |
| attribution uncertainty disclosed | `capacityBandPerCapita` travels on-chain with the conservative band, so the lender sees both ends |
| the two halves agree on the payload | `tests/test_chaincode_contract.py` pins the key set against the Go struct; `chaincode/cross_language_test.go` anchors the engine's own fixture |

## 5. Validation: what we ran and what it means

Run on `GigWala_Experimental_Synthetic_ML_1000_V2.csv` (n=1,000):

| measure | value | sample |
|---|---|---|
| evaluable for discrimination | 735 | gated tier excluded |
| AUC (risk score vs `SYNTHETIC_HIGH_STRESS`) | 0.9357 | n=735, 124 positives |
| Gini | 0.8715 | same |
| out-of-time holdout | **not available** | one 90-day window only |

Calibration is monotone: decile 1 (highest risk score) shows a 71.6% high-stress
rate, decile 5 onwards shows ~0%.

**Read this correctly.** The label is `SYNTHETIC_RULE_BASED_DEMO_ONLY_NOT_GROUND_TRUTH`
and was generated by a rule set built from the same feature families. A 0.94 AUC
here measures **agreement with your rule generator**. It is not evidence of
predictive power over real repayment. Two things follow:

1. Nothing in this number should go into a lender deck as model performance.
2. To get a real number we need real outcomes: loans disbursed, and observed
   repayment over 6–12 months.

Cohort stability is reported by data-quality flag, income band, capacity band and
evidence grade, with any cohort under 30 flagged as thin.

Swap-in/swap-out: at a 50% top slice (368 workers), the GAI view and an
income-only view disagree on **76 workers in and 76 out**. That count — how many
applicants the supplementary view moves, and which way — is the number a lender
actually asks for. It is in `validation_report.json`, and it is computed against
the synthetic label, so treat the direction as indicative and the magnitude as
untested.

## 6. Results on the 1,000-worker production batch

| measure | value |
|---|---|
| workers | 1,000 |
| scored (GAI present) | 976 |
| not scored — no verified income / thin | 24, all of them non-`COMPLETE` coverage |
| mean GAI | 68.83 (median 71.19, IQR 58.06–84.64) |
| evidence grades | E1 61 · E2 693 · E3 127 · E4 119 |
| capacity bands (headline, sole earner) | C1 228 · C2 74 · C3 57 · C4 80 · C5 561 |
| capacity bands (per capita) | C1 354 · C2 112 · C3 88 · C4 90 · C5 356 |
| band sensitive to household attribution | 346 (34.6%) |

One invariant worth keeping: **no `COMPLETE` worker is left unscored.** All 24
unscored rows carry a data-quality flag that already routes them to a human. A
test asserts this.

The 561 `C5_NOT_SERVICEABLE` rows are the headline finding, and most of them are
driven by the attribution assumption in §3.4, not by weak earnings. Median
verified monthly income in the batch is ₹17,473 against median essential outflow
of ₹10,752 — the gap, not the income, is the binding constraint.

## 7. Open questions for the team and the lender

1. **Household composition** (§3.4). The range is now sourced and disclosed, but
   the true share still needs a household-size or earner-count field in Layer B.
   346 workers change band across the range, so this is the highest-value field
   to add.
2. **A second cohort window.** Without it there is no out-of-time holdout and no
   stability claim across time. Everything else in the validation section is
   downstream of this.
3. **Real repayment outcomes.** Any label at all, even a small pilot cohort, is
   worth more than the synthetic tiers.
4. **Layer A ↔ Layer B join.** The transaction ledger in the collection uses
   `GW_SYN_0001`-style ids and the V2 feature set uses `GW_SYN_V2_0001`; overlap is
   **zero**, so no per-worker feature recompute was possible. A batch-level check
   (`scripts/layer_a_check.py`) now stands in for it, and it is informative:
   per-worker transaction counts agree to **0.12%** (161.35 vs 161.53), so the two
   files almost certainly describe the same batch — but credit totals differ by
   **1.37%** (₹99.74 lakh in Layer A against ₹98.37 lakh across the 15 Layer B
   buckets). That is *not* a refutation of your INR 0.0000 conservation claim,
   which is about the V2 pipeline internally; it is a V1-ledger-vs-V2-features
   comparison. Export the V2 ledger in the `GW_SYN_V2_` id space and the
   per-worker recompute becomes possible.
5. **Row count to reconcile.** The V1 transaction file parses to 161,349 data
   rows; the review package states 161,535. Worth a look before that number is
   quoted anywhere.
6. **The policy values.** `min_buffer_share_of_income`, `dti_ceiling`,
   `deduction_cap_pct_of_inflow`, `min_income_verification_rate`, the pillar
   weights and the knot tables are all placeholders. `Policy.placeholders()`
   lists them; the lender's risk and compliance teams own the real numbers.
7. **Regulatory posture.** E-mandate rules, effective-cost disclosure, grievance
   redressal and DPDP obligations are questions for the lender's compliance team.
   This note asserts nothing about what those rules require.
8. **E1 is nearly unreachable.** It needs `months_of_history ≥ 3.0` and the
   window is 90 days, so only 61 of 1,000 workers qualify. Either widen the
   history window or restate E1.

## 8. Next steps, in order

1. Add household composition (or an earner count) to Layer B. The HCES range is
   already in the pack; this replaces the range with a measurement. Until then,
   show the lender both ends and let them choose which to underwrite against.
2. Export the V2 Layer A ledger in the `GW_SYN_V2_` id space; then implement the
   per-worker feature-recompute check as a pipeline test that fails loudly on
   drift. The batch-level check is already wired and should be re-run against the
   V2 export to see whether the 1.37% gap closes.
3. Stand up a two-org DRUNIX network; run the integration tests that `MockStub`
   cannot cover — endorsement policy actually enforced, private data visible only
   to the authorised org.
4. Take the repayment failure path to the lender: what happens after
   `max_tenure_extension_weeks` of shortfall.
5. Replace the synthetic label with a pilot cohort's observed repayment and
   re-run validation with a time split.
