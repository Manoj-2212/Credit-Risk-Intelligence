"""Run the analysis and modelling stages in order for any dataset.

Used by the command line (python -m cri phase3) and by the Datasets page after an upload.
Each stage writes its own artefacts and manifest entry, so a failure leaves earlier
stages intact and later ones clearly missing.
"""

from __future__ import annotations

from collections.abc import Callable

from cri.datasets import Dataset
from cri.settings import DatabaseSettings, Settings

STEPS = ("split", "analysis", "models", "evaluation", "explain", "monitoring", "robustness")
STEP_LABELS = {
    "split": "Dividing the data into analysis, calibration, limit-check and test groups",
    "analysis": "Analysing customer groups and risk factors",
    "models": "Training and checking three risk models",
    "evaluation": "Testing the frozen models once on held-back data",
    "explain": "Scoring every customer and preparing explanations",
    "monitoring": "Checking for changes in customer data and running stress scenarios",
    "robustness": "Auditing fairness across customer groups and testing key assumptions",
}


def run_step(step: str, settings: Settings, db: DatabaseSettings, ds: Dataset, *, dbname: str | None = None):
    if step == "split":
        from cri.split import run_split
        return run_split(settings, db, ds, dbname=dbname)
    if step == "analysis":
        from cri.analysis import run_analysis
        return run_analysis(settings, db, ds, dbname=dbname)
    if step == "models":
        from cri.modeling import run_models
        return run_models(settings, db, ds, dbname=dbname)
    if step == "evaluation":
        from cri.evaluation import run_evaluation
        return run_evaluation(settings, db, ds, dbname=dbname)
    if step == "explain":
        from cri.explain import run_explain
        return run_explain(settings, db, ds, dbname=dbname)
    if step == "monitoring":
        from cri.monitoring import run_monitoring
        return run_monitoring(settings, db, ds, dbname=dbname)
    if step == "robustness":
        from cri.robustness import run_robustness
        return run_robustness(settings, db, ds, dbname=dbname)
    raise ValueError(step)


def run_all(settings: Settings, db: DatabaseSettings, ds: Dataset, *, start: str = "split",
            progress: Callable[[str, int, int], None] | None = None, dbname: str | None = None) -> dict:
    steps = STEPS[STEPS.index(start):]
    results = {}
    for i, step in enumerate(steps):
        if progress:
            progress(step, i, len(steps))
        results[step] = run_step(step, settings, db, ds, dbname=dbname)
    return results
