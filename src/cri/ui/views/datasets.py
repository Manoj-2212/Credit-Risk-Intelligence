"""Datasets: list and switch datasets, and upload a new one.

The upload flow: read the file (CSV or Excel), show what is in it, let the user map its
columns to roles and business fields, define the outcome, validate, then load it into
PostgreSQL 18 under its own key and run the same pipeline the command line runs.
Uploads never touch the reference dataset's tables or results.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from cri import artefacts
from cri.datasets import list_datasets, load_dataset, make_key
from cri.errors import CRIError
from cri.onboarding import (BUSINESS_FIELDS, ROLE_LABELS, MappingChoice, UploadError, duplicate_rows,
                            outcome_values, post_outcome_suspects, profile_columns, read_upload, suggest_mapping,
                            validate_mapping)
from cri.pipeline import STEP_LABELS, STEPS, run_all
from cri.settings import load_database_settings
from cri.ui import components as ui
from cri.ui.data import DATASET_KEY, Context
from cri.ui.views.common import start_page
from cri.validation import findings_frame, has_errors

LABEL_ROLE = {v: k for k, v in ROLE_LABELS.items()}
OUTCOME_KINDS = {
    "Default flag (for example 1 = defaulted, 0 = did not)": "default",
    "Repayment or loan status (for example “Charged Off”, “Fully Paid”, “Current”)": "status",
    "Another bad outcome (for example 90+ days past due)": "other",
}


def render() -> None:
    ctx, _ = start_page("datasets")
    _catalogue(ctx)
    _upload(ctx)


# --------------------------------------------------------------------------------
# list, switch, run, delete

def _switch(key: str) -> None:
    st.session_state[DATASET_KEY] = key
    st.query_params["ds"] = key


def _catalogue(ctx: Context) -> None:
    ui.section("Your datasets", "Each dataset has its own tables in PostgreSQL and its own results. Switching only "
                                "changes what the pages show.")
    rows = []
    for d in list_datasets(ctx.settings):
        try:
            ds = load_dataset(ctx.settings, d["key"])
        except CRIError as exc:
            rows.append({"key": d["key"], "name": d["name"], "kind": d["kind"], "error": str(exc)})
            continue
        man = artefacts.read_manifest(ctx.settings.dataset_artefacts(ds.key)).get("stages", {})
        ingest = man.get("ingest", {})
        done = [s for s in STEPS if man.get(s) and man[s].get("status", "succeeded") == "succeeded"]
        rows.append({"key": ds.key, "name": ds.name, "kind": d["kind"], "rows": ingest.get("loaded_rows"),
                     "source": ingest.get("source_file") or ingest.get("source_kind", ""),
                     "done": len(done), "outcome": ds.outcome_label, "entity": ds.entity_label})
    for r in rows:
        current = r["key"] == ctx.ds.key
        with st.container(border=True):
            c1, c2, c3 = st.columns([5, 3, 2.2], vertical_alignment="center")
            with c1:
                tag = "Reference dataset" if r["kind"] == "specification" else "Uploaded"
                st.html(f'<div style="font-weight:600;font-size:1rem">{ui.escape(r["name"])}'
                        + (' <span class="cri-mode">Showing now</span>' if current else "") + "</div>"
                        f'<div class="cri-caption" style="margin:0.15rem 0 0">{ui.escape(tag)} · key '
                        f'<code>{ui.escape(r["key"])}</code>'
                        + (f' · {ui.fmt_int(r["rows"])} {ui.escape(r.get("entity", "row"))}s' if r.get("rows") else "")
                        + (f' · {ui.escape(str(r["source"]))}' if r.get("source") else "") + "</div>")
            with c2:
                if "error" in r:
                    st.html(ui.badge("error", "Configuration damaged"))
                else:
                    n = r["done"]
                    sev = "pass" if n == len(STEPS) else "warning" if n else "neutral"
                    st.html(ui.badge(sev, f"Analyses {n} of {len(STEPS)} complete"))
            with c3:
                b1, b2 = st.columns(2)
                with b1:
                    st.button("Open", key=f"ds_open_{r['key']}", disabled=current, on_click=_switch, args=(r["key"],),
                              width="stretch", type="primary" if not current else "secondary")
                with b2:
                    if r["kind"] == "uploaded":
                        with st.popover("More", width="stretch"):
                            _manage(ctx, r)
    st.html('<p class="cri-caption">The reference dataset is the UCI Default of Credit Card Clients data '
            '(Taiwan, 2005). It is managed from the command line and cannot be replaced or deleted here.</p>')


def _manage(ctx: Context, r: dict) -> None:
    if st.button("Run all analyses again", key=f"ds_run_{r['key']}", width="stretch"):
        _run_pipeline(ctx, r["key"])
    st.divider()
    confirm = st.checkbox("I understand this deletes the dataset's tables and results", key=f"ds_conf_{r['key']}")
    if st.button("Delete dataset", key=f"ds_del_{r['key']}", disabled=not confirm, type="primary", width="stretch"):
        from cri.uploads import delete_upload
        try:
            delete_upload(ctx.settings, load_database_settings(), r["key"])
        except Exception as exc:  # noqa: BLE001 - shown to the user
            ui.error_state("Deleting the dataset", exc)
            return
        if st.session_state.get(DATASET_KEY) == r["key"]:
            st.session_state.pop(DATASET_KEY, None)
            st.query_params.pop("ds", None)
        st.rerun()


def _run_pipeline(ctx: Context, key: str) -> bool:
    ds = load_dataset(ctx.settings, key)
    with st.status("Running analyses…", expanded=True) as status:
        def progress(step: str, i: int, n: int) -> None:
            status.update(label=f"Step {i + 1} of {n}: {STEP_LABELS.get(step, step)}")
            st.write(f"{STEP_LABELS.get(step, step)}…")
        try:
            run_all(ctx.settings, load_database_settings(), ds, progress=progress)
        except CRIError as exc:
            status.update(label="An analysis step stopped", state="error")
            st.error(f"**{exc}** The steps before it were saved; the pages show what is available.",
                     icon=":material/error:")
            return False
        except Exception as exc:  # noqa: BLE001
            status.update(label="An analysis step failed", state="error")
            ui.error_state("The analysis run", exc)
            return False
        status.update(label="All analyses complete", state="complete")
    return True


# --------------------------------------------------------------------------------
# upload

def _upload(ctx: Context) -> None:
    ui.section("Add a dataset", "Upload a loan or credit file with one row per customer or loan and a column that "
                                "records whether each one defaulted.")
    with st.expander("What files work, and what happens to them", icon=":material/info:"):
        ui.bullet_list([
            "CSV (comma, semicolon, tab or pipe separated) or Excel (.xlsx, .xls), up to 200 MB and 2 million rows.",
            "At least 200 rows, with at least 20 defaults and 20 non-defaults. Results become reliable from about "
            "2,000 rows.",
            "The file is stored in its own PostgreSQL table under a new key. The reference dataset and other uploads "
            "are never changed.",
            "Columns recorded after the outcome (amounts recovered, total repaid) must be excluded, or the models "
            "would learn the answer. Suspicious names are excluded automatically; check the rest.",
            "Sensitive columns (gender, age, nationality) can be kept for checking fairness but are never used to "
            "predict risk."])
    up = st.file_uploader("Choose a CSV or Excel file", type=["csv", "txt", "tsv", "xlsx", "xls"], key="up_file")
    if up is None:
        return
    data = up.getvalue()
    sheet = None
    if up.name.lower().endswith((".xlsx", ".xls")):
        try:
            _, first = _read(data, up.name, None)
            if len(first.sheets) > 1:
                sheet = st.selectbox("Sheet", first.sheets, key="up_sheet")
        except UploadError as exc:
            st.error(str(exc), icon=":material/error:")
            return
    try:
        frame, info = _read(data, up.name, sheet)
    except UploadError as exc:
        st.error(f"**This file could not be read.** {exc}", icon=":material/error:")
        return
    profile = _profile(info.sha256, sheet, frame)
    dups = duplicate_rows(frame)
    missing_cells = int(frame.isna().sum().sum())

    st.html('<div class="cri-sub">1 · What is in the file</div>')
    ui.kpi_strip([ui.Kpi("Rows", ui.fmt_int(info.rows), info.name[:40]),
                  ui.Kpi("Columns", ui.fmt_int(info.columns), f"{info.size_bytes / 1e6:,.1f} MB · "
                         + (f"sheet {info.sheet}" if info.kind == "excel" else f"{info.encoding}, '{info.delimiter}'")),
                  ui.Kpi("Empty cells", ui.fmt_pct(missing_cells / max(frame.size, 1)), f"{missing_cells:,} cells"),
                  ui.Kpi("Duplicate rows", ui.fmt_int(dups), "Identical in every column")])
    t1, t2 = st.tabs(["Preview", "Column profile"])
    with t1:
        st.dataframe(frame.head(100), width="stretch", height=300)
        ui.note(f"First {min(100, len(frame))} of {len(frame):,} rows.")
    with t2:
        prof = profile.rename(columns={"column": "Column", "detected": "Detected type", "missing_share": "Empty %",
                                       "distinct": "Distinct values", "examples": "Examples", "min": "Min",
                                       "median": "Median", "max": "Max", "unusual_note": "Unusual values"})
        prof["Empty %"] = prof["Empty %"] * 100
        st.dataframe(prof[["Column", "Detected type", "Empty %", "Distinct values", "Examples", "Min", "Median",
                           "Max", "Unusual values"]], hide_index=True, width="stretch", height=320,
                     column_config={"Empty %": st.column_config.ProgressColumn(format="%.1f%%", min_value=0,
                                                                               max_value=100)})

    sugg = _suggest(info.sha256, sheet, frame, profile)
    st.html('<div class="cri-sub">2 · What each column is</div>')
    ui.note("Suggestions are a starting point; change any role. Only risk factors are used to predict default.")
    editor = pd.DataFrame({"Column": frame.columns,
                           "Detected": profile["detected"].to_numpy(),
                           "Role": [ROLE_LABELS[sugg["roles"].get(c, "exclude")] for c in frame.columns],
                           "Examples": profile["examples"].to_numpy()})
    edited = st.data_editor(editor, hide_index=True, width="stretch", height=min(420, 38 + 35 * len(editor)),
                            disabled=["Column", "Detected", "Examples"], key=f"up_roles_{info.sha256[:12]}",
                            column_config={"Role": st.column_config.SelectboxColumn(
                                options=list(ROLE_LABELS.values()), required=True, width="medium")})
    roles = {c: LABEL_ROLE[r] for c, r in zip(edited["Column"], edited["Role"])}
    suspects = [c for c in post_outcome_suspects(frame.columns) if roles.get(c) in ("numeric", "category")]
    if suspects:
        ui.banner("warning", "Possible after-the-fact columns are set as risk factors.",
                  f"{', '.join(suspects)}: these names usually describe what happened after the outcome. "
                  "Using them would make the models look far better than they are.")
    outcomes = [c for c, r in roles.items() if r == "outcome"]
    if len(outcomes) != 1:
        st.error("Set exactly one column as the outcome (the column that records default)."
                 if not outcomes else f"Only one outcome column is allowed; {len(outcomes)} are set.",
                 icon=":material/error:")
        return
    outcome = outcomes[0]

    st.html('<div class="cri-sub">3 · What the outcome means</div>')
    c1, c2 = st.columns([2, 3], gap="large")
    values = outcome_values(frame[outcome])
    from cri.onboarding import _norm_value, suggest_outcome_values
    norm = sorted({_norm_value(v) for v in frame[outcome].dropna().unique()})
    pos0, neg0 = (sugg["positive"], sugg["negative"]) if outcome == sugg["outcome"] else \
        suggest_outcome_values(frame[outcome])
    with c1:
        kind = st.radio(f"The column “{outcome}” records", list(OUTCOME_KINDS), key="up_kind")
        label = st.text_input("Call the bad outcome", "default" if OUTCOME_KINDS[kind] != "other" else "bad outcome",
                              key="up_outlabel", max_chars=40)
    with c2:
        if len(norm) > 60:
            st.error(f"“{outcome}” has {len(values):,} different values; an outcome needs a few categories.",
                     icon=":material/error:")
            return
        positive = st.multiselect(f"Values that mean {label}", norm, default=[v for v in pos0 if v in norm],
                                  key=f"up_pos_{outcome}")
        negative = st.multiselect("Values that mean no default (repaid or performing)",
                                  [v for v in norm if v not in positive],
                                  default=[v for v in neg0 if v in norm and v not in positive], key=f"up_neg_{outcome}")
        unknown = [v for v in norm if v not in positive and v not in negative]
        counts = frame[outcome].map(lambda v: _norm_value(v) if pd.notna(v) else None).value_counts()
        if unknown:
            ui.note(f"Not decided yet: {', '.join(unknown[:8])}{'…' if len(unknown) > 8 else ''} "
                    f"({int(counts.reindex(unknown).fillna(0).sum()):,} rows). These are scored by the models but "
                    "not used to build or test them, for example loans that are still running.")
        n_pos = int(counts.reindex(positive).fillna(0).sum())
        n_neg = int(counts.reindex(negative).fillna(0).sum())
        if n_pos + n_neg:
            ui.note(f"{n_pos:,} rows count as {label} and {n_neg:,} as no default: a rate of "
                    f"{ui.fmt_pct(n_pos / (n_pos + n_neg))}.")

    st.html('<div class="cri-sub">4 · Business fields and details</div>')
    usable = [c for c, r in roles.items() if r in ("numeric", "category", "date", "sensitive")]
    cols = st.columns(len(BUSINESS_FIELDS))
    business = {}
    for (fld, text), col in zip(BUSINESS_FIELDS.items(), cols):
        with col:
            opts = [None] + [c for c in usable if (roles[c] == "date") == (fld == "date")]
            default = sugg["business"].get(fld)
            business[fld] = st.selectbox(text, opts, index=opts.index(default) if default in opts else 0,
                                         format_func=lambda v: "Not in this file" if v is None else v,
                                         key=f"up_biz_{fld}")
    missing_biz = [BUSINESS_FIELDS[k] for k, v in business.items() if v is None]
    if missing_biz:
        ui.note("Without " + ", ".join(m.lower() for m in missing_biz) + ", the views that need them (for example "
                "amounts at risk, trends over time) will say they are unavailable instead of guessing.")
    taken = {d["key"] for d in list_datasets(ctx.settings)}
    c1, c2, c3, c4 = st.columns([3, 2, 1.4, 1.4])
    with c1:
        name = st.text_input("Dataset name", info.name.rsplit(".", 1)[0].replace("_", " ").strip()[:60],
                             key="up_name", max_chars=60)
    key = make_key(name, taken)
    with c2:
        entity = st.selectbox("Each row is a", ["loan", "customer", "account", "applicant"], key="up_entity")
    with c3:
        currency = st.text_input("Currency", "", key="up_currency", max_chars=4, placeholder="e.g. $")
    with c4:
        st.text_input("Key", key, disabled=True, key=f"up_key_{key}", help="Used for its tables and results.")
    description = st.text_input("Description (optional)", "", key="up_desc", max_chars=200,
                                placeholder="Where the data comes from and what period it covers")

    choice = MappingChoice(name=name.strip() or key, key=key, roles=roles, outcome=outcome, positive=positive,
                           negative=negative, business={k: v for k, v in business.items() if v},
                           entity_label=entity, outcome_label=label.strip() or "default", currency=currency.strip(),
                           description=description.strip())
    st.html('<div class="cri-sub">5 · Check and load</div>')
    findings = validate_mapping(frame, choice)
    ff = findings_frame(findings)
    errors = ff[ff["severity"] == "error"] if not ff.empty else ff
    warns = ff[ff["severity"] == "warning"] if not ff.empty else ff
    items = [("risk", f"{r.title}.", r.reason or r.detail or "") for r in errors.itertuples()]
    items += [("watch", f"{r.title}.", r.reason or r.detail or "") for r in warns.itertuples()]
    if not items:
        items = [("good", "No problems found.", "The mapping is ready to load.")]
    ui.findings(items, title="Must fix before loading" if len(errors) else "Checks")
    blocked = has_errors(findings)
    if st.button("Load the dataset and run all analyses", type="primary", disabled=blocked, key="up_go",
                 icon=":material/upload:"):
        _save_and_run(ctx, frame, info, choice)


@st.cache_data(show_spinner="Reading the file…", max_entries=4)
def _read(data: bytes, name: str, sheet: str | None):
    return read_upload(data, name, sheet)


@st.cache_data(show_spinner="Profiling columns…", max_entries=4)
def _profile(sha: str, sheet: str | None, _frame: pd.DataFrame) -> pd.DataFrame:
    return profile_columns(_frame)


@st.cache_data(show_spinner=False, max_entries=4)
def _suggest(sha: str, sheet: str | None, _frame: pd.DataFrame, _profile: pd.DataFrame) -> dict:
    return suggest_mapping(_frame, _profile)


def _save_and_run(ctx: Context, frame: pd.DataFrame, info, choice: MappingChoice) -> None:
    from cri.uploads import save_upload
    try:
        db = load_database_settings()
        with st.spinner("Loading into PostgreSQL and checking the load…"):
            result = save_upload(ctx.settings, db, frame, info, choice)
    except CRIError as exc:
        st.error(f"**The dataset was not loaded.** {exc}", icon=":material/error:")
        return
    except Exception as exc:  # noqa: BLE001 - e.g. the database is not running
        st.error("**The database could not be reached or refused the load.** Check that PostgreSQL is running "
                 f"(`docker compose up -d`). Details: {type(exc).__name__}: {exc}", icon=":material/database:")
        return
    st.success(f"Loaded {result['rows']:,} rows as “{choice.name}”.", icon=":material/check_circle:")
    if _run_pipeline(ctx, choice.key):
        st.button("Open this dataset", type="primary", on_click=_switch, args=(choice.key,), key="up_open")
