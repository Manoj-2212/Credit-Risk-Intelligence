"""Background runs of the analysis pipeline, one at a time per dataset."""

from __future__ import annotations

import threading
import traceback
import uuid
from datetime import datetime, timezone

from cri import artefacts
from cri.datasets import load_dataset
from cri.errors import CRIError
from cri.pipeline import STEP_LABELS
from cri.settings import Settings, load_database_settings

EXTRA_LABELS = {"features": "Building the customer features", "eda": "Summarising customer groups"}
_LOCK = threading.Lock()
JOBS: dict[str, dict] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def plan_steps(settings: Settings, key: str) -> list[str]:
    """Which stages a full run needs. Loading the source file (ingest) is not repeated here."""
    ds = load_dataset(settings, key)
    stages = artefacts.read_manifest(settings.dataset_artefacts(key)).get("stages", {})
    if "ingest" not in stages:
        raise CRIError("The data has not been loaded yet. Run once in a terminal: python -m cri phase1"
                       if ds.kind == "specification" else "This upload was not loaded. Delete it and upload again.")
    steps: list[str] = []
    if "split" not in stages:
        steps.append("split")
    if ds.kind == "specification":
        if "features" not in stages:
            steps.append("features")
        if "eda" not in stages or "split" not in stages:
            steps.append("eda")
    steps += ["analysis", "models", "evaluation", "explain", "monitoring", "robustness"]
    return steps


def _run_one(step: str, settings: Settings, ds) -> None:
    db = load_database_settings(settings.root)
    if step == "features":
        from cri.features import run_features
        run_features(settings, db, ds.spec)
    elif step == "eda":
        from cri.eda import run_eda
        run_eda(settings, db, ds.spec)
    else:
        from cri.pipeline import run_step
        run_step(step, settings, db, ds)


def active_job(key: str) -> dict | None:
    for job in JOBS.values():
        if job["dataset"] == key and job["state"] == "running":
            return job
    return None


def start(settings: Settings, key: str) -> dict:
    with _LOCK:
        running = active_job(key)
        if running:
            return running
        steps = plan_steps(settings, key)
        job = {"id": uuid.uuid4().hex[:12], "dataset": key, "state": "running", "steps": steps,
               "labels": [STEP_LABELS.get(s) or EXTRA_LABELS.get(s, s) for s in steps],
               "current": 0, "started_at": _now(), "finished_at": None, "error": None}
        JOBS[job["id"]] = job

    def work() -> None:
        ds = load_dataset(settings, key)
        try:
            for i, step in enumerate(steps):
                job["current"] = i
                _run_one(step, settings, ds)
            job["current"] = len(steps)
            job["state"] = "succeeded"
        except CRIError as exc:
            job["state"], job["error"] = "failed", str(exc)
        except Exception as exc:  # noqa: BLE001 - reported to the user, details in the log
            job["state"], job["error"] = "failed", f"{type(exc).__name__}: {exc}"
            traceback.print_exc()
        finally:
            job["finished_at"] = _now()

    threading.Thread(target=work, name=f"cri-run-{key}", daemon=True).start()
    return job
