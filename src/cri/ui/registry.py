"""Pages, their names in each mode, and the pipeline stages that feed them.

Business Mode (the default) speaks the language of credit-risk managers and loan
officers. Analyst Mode keeps the technical names and adds three analyst-only pages.
One table drives navigation and every not-available state.
"""

from __future__ import annotations

from dataclasses import dataclass

# Highest development phase whose pipeline stages exist in this version.
CURRENT_PHASE = 3


@dataclass(frozen=True)
class Stage:
    key: str
    label: str
    business: str
    command: str


@dataclass(frozen=True)
class Page:
    slug: str
    file: str
    business: str
    analyst: str
    section_business: str
    section_analyst: str
    icon: str
    question: str
    question_analyst: str
    stages: tuple[str, ...]
    analyst_only: bool = False

    def title(self, analyst: bool) -> str:
        return self.analyst if analyst else self.business

    def section(self, analyst: bool) -> str:
        return self.section_analyst if analyst else self.section_business

    def ask(self, analyst: bool) -> str:
        return self.question_analyst if analyst else self.question


STAGES: dict[str, Stage] = {s.key: s for s in (
    Stage("ingest", "Ingest and validate", "Load and check the data", "python -m cri ingest"),
    Stage("split", "Partition", "Set aside data for fair testing", "python -m cri split"),
    Stage("features", "Build features", "Prepare customer risk factors", "python -m cri features"),
    Stage("eda", "Train-only analysis", "Analyse customer groups", "python -m cri analyse"),
    Stage("analysis", "Risk-factor analysis", "Analyse risk factors", "python -m cri analyse"),
    Stage("models", "Train models", "Train the risk models", "python -m cri models"),
    Stage("evaluation", "Final evaluation", "Test the models on held-back data", "python -m cri evaluate"),
    Stage("explain", "Scores and explanations", "Score every customer", "python -m cri explain"),
    Stage("monitoring", "Monitoring", "Check for changes and run stress scenarios", "python -m cri monitor"),
)}

PAGES: tuple[Page, ...] = (
    Page("portfolio", "00_portfolio.py", "Loan Portfolio", "Portfolio Overview", "Portfolio", "Portfolio",
         ":material/account_balance:",
         "How is the portfolio performing, how much of it is at risk, and what needs attention?",
         "Portfolio composition, observed default rate (Train) and model-based risk distribution (all accounts).",
         ("ingest",)),
    Page("customer_groups", "01_customer_groups.py", "Customer Groups", "Segment Analysis", "Customers", "Analysis",
         ":material/groups:",
         "Which groups of customers default more often, and how sure can we be?",
         "Default rate by segment with Wilson 95% intervals, Train partition only.",
         ("eda",)),
    Page("risk_factors", "02_risk_factors.py", "Risk Factors", "Feature Associations", "Customers", "Analysis",
         ":material/insights:",
         "Which customer characteristics are associated with default?",
         "Information value, univariate ranking power and default rate by bin for every feature (Train only).",
         ("analysis",)),
    Page("explanation", "03_customer_explanation.py", "Customer Risk Explanation", "Applicant Explainer",
         "Customers", "Models", ":material/person_search:",
         "What risk does this customer carry, and why?",
         "Calibrated probabilities, scorecard reason codes and LightGBM TreeSHAP contributions per account.",
         ("explain",)),
    Page("risk_models", "04_risk_models.py", "Compare Risk Models", "Model Comparison", "Lending decisions",
         "Models", ":material/compare_arrows:",
         "How well does each model separate good and bad customers, and can its predictions be trusted?",
         "Test-partition discrimination, Brier score, reliability and expected cost with bootstrap intervals.",
         ("evaluation",)),
    Page("risk_limit", "05_risk_limit.py", "Lending Risk Limit", "Cutoff Simulator", "Lending decisions", "Models",
         ":material/tune:",
         "What happens to reviews, missed defaults and cost if the risk limit moves?",
         "Expected cost across probability thresholds on Threshold-validation; frozen threshold on Test.",
         ("models",)),
    Page("monitoring", "06_risk_monitoring.py", "Risk Monitoring", "Drift and Stress Test", "Oversight",
         "Monitoring", ":material/monitor_heart:",
         "What is changing, what needs attention, and what if conditions get worse?",
         "PSI by feature and partition, performance by partition, early warnings and stress scenarios.",
         ("monitoring",)),
    Page("data_health", "07_data_health.py", "Data Health", "Data Quality", "Oversight", "Data",
         ":material/health_and_safety:",
         "Can the data behind these results be trusted?",
         "Validation findings, column profile, coded values and load reconciliation.",
         ("ingest",)),
    Page("datasets", "08_datasets.py", "Datasets", "Datasets", "Data", "Data", ":material/database:",
         "Upload a dataset, map its columns and switch between datasets.",
         "Upload, profile, map, validate, load into PostgreSQL 18 and run the pipeline.",
         ()),
    Page("statistics", "10_statistics.py", "Statistical Analysis", "Statistical Analysis", "Analyst tools",
         "Analysis", ":material/query_stats:",
         "Correlations, distributions, tests and outliers.",
         "Spearman correlations, distributions by outcome, association tests and IQR outliers (Train only).",
         ("analysis",), analyst_only=True),
    Page("validation", "11_model_validation.py", "Model Validation", "Model Validation", "Analyst tools", "Models",
         ":material/verified:",
         "Cross-validation, curves, calibration and model internals.",
         "CV folds, ROC and PR curves, calibrator choice, coefficients, scorecard points and importance.",
         ("models",), analyst_only=True),
    Page("features", "12_features_leakage.py", "Features and Leakage", "Features and Leakage", "Analyst tools",
         "Data", ":material/shield:",
         "Feature catalogue, partitions and leakage controls.",
         "Feature catalogue and SQL, partition sizes, CV folds, which stage read which partition, lineage hashes.",
         ("features",), analyst_only=True),
)

SECTIONS_BUSINESS = ("Portfolio", "Customers", "Lending decisions", "Oversight", "Data")
SECTIONS_ANALYST = ("Portfolio", "Analysis", "Models", "Monitoring", "Data")


def page(slug: str) -> Page:
    for p in PAGES:
        if p.slug == slug:
            return p
    raise KeyError(slug)


def navigation_plan(analyst: bool) -> dict[str, list[Page]]:
    """The sidebar's sections and pages for a mode. Analyst-only pages appear once, under
    "Analyst tools", and never in Business Mode."""
    sections = SECTIONS_ANALYST if analyst else SECTIONS_BUSINESS
    plan = {sec: [p for p in PAGES if not p.analyst_only and p.section(analyst) == sec] for sec in sections}
    if analyst:
        plan["Analyst tools"] = [p for p in PAGES if p.analyst_only]
    return {k: v for k, v in plan.items() if v}
