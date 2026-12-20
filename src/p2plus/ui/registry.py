"""The eight dashboard modules and the pipeline stages that feed them.

One table drives navigation, the module directory on the home page and every
not-available state, so a page can never show an empty chart without saying what is
missing, which stage produces it, the command to run and the phase it is planned for.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Stage:
    key: str
    label: str
    produces: str
    command: str
    phase: int


@dataclass(frozen=True)
class Module:
    number: int
    slug: str
    title: str
    section: str
    icon: str
    question: str
    stages: tuple[str, ...]          # stages whose output the module needs
    phase: int


STAGES: dict[str, Stage] = {s.key: s for s in (
    Stage("ingest", "Ingest and validate", "Typed raw table, data-quality findings and profiles",
          "python -m p2plus ingest", 1),
    Stage("split", "Partition", "Train / Calibration / Threshold-validation / Test assignment and CV folds",
          "python -m p2plus split", 1),
    Stage("features", "Features and EDA", "Clean and feature views, Train-only segment analysis",
          "python -m p2plus features", 2),
    Stage("models", "Train models", "Logistic Regression, WoE scorecard and LightGBM with CV results",
          "python -m p2plus train", 3),
    Stage("calibration", "Calibrate", "Chosen calibrator per model, fitted on the Calibration partition",
          "python -m p2plus calibrate", 3),
    Stage("threshold", "Verify threshold", "Cost-based threshold verified on Threshold-validation",
          "python -m p2plus threshold", 3),
    Stage("evaluation", "Final evaluation", "Single, guarded evaluation on the Test partition",
          "python -m p2plus evaluate --final", 3),
    Stage("explain", "Explanations", "Scorecard reason codes and SHAP values for Test clients",
          "python -m p2plus explain", 4),
    Stage("audit", "Segments and audit", "Segment metrics and the sensitive-attribute performance audit",
          "python -m p2plus audit", 5),
    Stage("stability", "Stability and stress", "PSI, month-over-month input stability, shift and stress scenarios",
          "python -m p2plus stability", 5),
)}

MODULES: tuple[Module, ...] = (
    Module(1, "data_quality", "Data Quality", "Data", ":material/fact_check:",
           "Which columns are unreliable, and what was done about them?", ("ingest",), 1),
    Module(2, "portfolio_overview", "Portfolio Overview", "Data", ":material/pie_chart:",
           "Where is the default rate higher, and how sure are we?", ("split", "features"), 2),
    Module(3, "model_comparison", "Model Comparison", "Models", ":material/compare_arrows:",
           "Does LightGBM beat the scorecard and Logistic Regression, and by how much?", ("evaluation",), 3),
    Module(4, "calibration", "Calibration", "Models", ":material/tune:",
           "Can the predicted probabilities be trusted?", ("calibration", "evaluation"), 4),
    Module(5, "cutoff_simulator", "Cutoff Simulator", "Decisions", ":material/rule:",
           "Which cutoff is best under these cost assumptions?", ("threshold", "evaluation"), 4),
    Module(6, "segments_audit", "Segments and Audit", "Governance", ":material/groups:",
           "Where does the model fail or differ across groups?", ("audit",), 5),
    Module(7, "drift_stress", "Drift and Stress Test", "Governance", ":material/monitoring:",
           "How stable are distributions, and how sensitive are results to simulated shifts?", ("stability",), 5),
    Module(8, "applicant_explainer", "Applicant Explainer", "Decisions", ":material/person_search:",
           "Why did this cardholder get this score?", ("explain",), 4),
)

SECTIONS = ("Data", "Models", "Decisions", "Governance")


def module(slug: str) -> Module:
    for m in MODULES:
        if m.slug == slug:
            return m
    raise KeyError(slug)
