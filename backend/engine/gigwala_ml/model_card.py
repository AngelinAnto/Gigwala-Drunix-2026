"""Model card generation.

A model card that does not state where the label came from is a marketing
document. The provenance block below is generated from the contract object, so
it cannot drift out of sync with what was actually trained.
"""

from __future__ import annotations

from typing import Any

from .labels import LabelContract
from .model import Scorecard, iv_report

BANNER = "MODEL CARD - NOT FOR CREDIT DECISIONS UNTIL THE LABEL IS REAL"


def render(
    card: Scorecard,
    contract: LabelContract,
    train_summary: dict[str, Any],
    test_summary: dict[str, Any],
    calibration_rows: list[dict],
    psi_value: float,
    psi_label: str,
    split_kind: str,
) -> str:
    ivs = iv_report(card)
    synthetic = contract.is_synthetic

    lines: list[str] = []
    a = lines.append

    a(f"# {BANNER}")
    a("")
    a(f"`{card.version}`")
    a("")
    if synthetic:
        a("> **This model is trained on a simulated label.** It demonstrates that the "
          "pipeline works. It says nothing about who repays. Do not put these numbers in "
          "a lender deck, and do not use this model to make or inform a lending decision.")
        a("")
    a("## 1. What this model is")
    a("")
    a("A binned logistic scorecard over 14 cash-flow features. Each feature is cut into "
      "quantile bins, each bin is mapped to its weight of evidence, and the bins are "
      "combined by logistic regression. Every bin is a statement a credit officer can "
      "read and an auditor can challenge.")
    a("")
    a(f"- Rows used to fit: **{card.n_train}**")
    a(f"- Events in the fit: **{card.n_events}**")
    a(f"- Split used: `{split_kind}`")
    a("")
    a("## 2. Where the label came from")
    a("")
    a(f"- Label name: `{contract.name}`")
    a(f"- Event: {contract.event}")
    a(f"- Observation window: {contract.observation_window_days} days")
    a(f"- Performance window: {contract.performance_window_months} months")
    a(f"- **Provenance: `{contract.provenance}`**")
    a("")
    if synthetic:
        a("The label was produced by a behavioural cash-flow simulation, not by observed "
          "repayment. The simulator is deliberately independent of the engine's scorecard "
          "(it never reads the GAI or the capacity band), which makes it a different "
          "generator rather than a copy of the rules. That is still not evidence.")
        a("")
    a("Fields the lender must ratify before this label is used for anything real:")
    a("")
    for item in contract.ratify_with_lender:
        a(f"- {item}")
    a("")
    a("## 3. Performance")
    a("")
    a("| metric | train | test |")
    a("|---|---|---|")
    for key in ("n", "events", "base_rate", "auc", "gini", "ks"):
        a(f"| {key} | {train_summary.get(key)} | {test_summary.get(key)} |")
    a("")
    if test_summary.get("baseline_auc") is not None:
        a(f"The engine's own GAI, used as a ranking, scores AUC "
          f"**{test_summary['baseline_auc']}** on the same test rows.")
        a("")
    if synthetic:
        a("**These numbers measure how well the model reproduces the simulator.** A high "
          "AUC here means the features carry the signal the simulator used, which is "
          "expected and is not a credit result.")
        a("")
    a("## 4. Calibration")
    a("")
    a("| decile | n | predicted | observed | gap |")
    a("|---|---|---|---|---|")
    for row in calibration_rows:
        a(f"| {row['decile']} | {row['n']} | {row['mean_predicted']:.3f} | "
          f"{row['observed_rate']:.3f} | {row['gap']:+.3f} |")
    a("")
    a("## 5. Stability")
    a("")
    a(f"Population Stability Index between train and test scores: **{psi_value:.4f}** "
      f"({psi_label}). Conventional reading: below 0.10 stable, 0.10-0.25 watch, above "
      "0.25 shifted.")
    a("")
    a("## 6. Feature strength")
    a("")
    a("| feature | IV | strength | monotonic | coefficient |")
    a("|---|---|---|---|---|")
    for row in ivs:
        a(f"| {row['feature']} | {row['iv']:.4f} | {row['strength']} | "
          f"{'yes' if row['monotonic'] else 'no'} | {row['coefficient']:+.4f} |")
    a("")
    strong = [r for r in ivs if r["iv"] > 0.5]
    if strong:
        a(f"> **Leakage flag: {len(strong)} feature(s) show IV above 0.5.** In a credit "
          "model that usually means the label was derived from the features. Here it is "
          "expected: the simulator computes a monthly surplus from income and spend, and "
          "the feature set contains those same ratios. The model is partly recovering the "
          "simulator's arithmetic. Only real repayment outcomes clear this flag.")
        a("")
    a("A non-monotonic feature is not automatically wrong, but in a lending model it needs "
      "a written explanation before it goes live.")
    a("")
    a("## 7. Limitations")
    a("")
    for item in (
        "The label is simulated. Every performance number above inherits that.",
        "The population is a bootstrap of 1,000 synthetic workers, not a sample of India.",
        "No geography, no employer identity and no credit-bureau history are in the features.",
        "Extreme inputs clamp at the edges of the bin tables, so behaviour far outside the "
        "observed income range is untested.",
        "Fairness across gender, caste, religion and region cannot be assessed: none of "
        "those fields are collected, which is correct for privacy and limiting for fairness.",
        "The model has never been through a champion-challenger cycle or a backtest on "
        "disbursed loans.",
    ):
        a(f"- {item}")
    a("")
    a("## 8. What would make this real")
    a("")
    a("1. Disbursed loans and observed repayment over 6-12 months.")
    a("2. A second cohort window so the split is genuinely out of time.")
    a("3. Lender sign-off on the label contract in section 2.")
    a("4. A backtest against the lender's own approved population, not ours.")
    a("")
    a("## 9. How it is used")
    a("")
    a("It is not used to decide anything. The output is a probability used as one input "
      "inside a lender's policy engine, alongside the GigWala evidence pack. The bank or "
      "NBFC makes every lending decision.")
    a("")
    return "\n".join(lines)
