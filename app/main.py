"""Streamlit entry point: python -m cri app   (or: streamlit run app/main.py)

The sidebar holds the three things that change what every page shows: the dataset, the
mode (Business by default, Analyst for technical detail) and the navigation."""

from pathlib import Path

import streamlit as st

from cri import __version__
from cri.datasets import list_datasets
from cri.settings import load_settings
from cri.ui import components as ui
from cri.ui.data import DATASET_KEY, MODE_KEY, context_or_stop, current_dataset, current_mode
from cri.ui.registry import navigation_plan
from cri.ui.theme import apply_base_style
from cri.ui.views.common import data_source_chip, model_chip

ASSETS = Path(__file__).parent / "assets"

st.set_page_config(page_title="Credit Risk Intelligence", page_icon=str(ASSETS / "mark.svg"),
                   layout="wide", initial_sidebar_state="expanded")
apply_base_style()
st.logo(str(ASSETS / "wordmark.svg"), size="large", icon_image=str(ASSETS / "mark.svg"))

settings = load_settings()
known = list_datasets(settings)
names = {d["key"]: d["name"] + (" (uploaded)" if d["kind"] == "uploaded" else "") for d in known}
current_dataset(settings)
current_mode()


def _sync() -> None:
    st.query_params["ds"] = st.session_state[DATASET_KEY]
    st.query_params["mode"] = st.session_state[MODE_KEY].lower()


with st.sidebar:
    st.selectbox("Dataset", list(names), format_func=names.get, key=DATASET_KEY, on_change=_sync,
                 help="Each dataset has its own tables and results. Switching never changes another dataset.")
    st.segmented_control("View", ["Business", "Analyst"], key=MODE_KEY, on_change=_sync, width="stretch",
                         help="Business: plain banking language. Analyst: statistical and technical detail.")
    if st.session_state.get(MODE_KEY) is None:      # the control was clicked off; keep a mode selected
        st.session_state[MODE_KEY] = "Business"

analyst = st.session_state[MODE_KEY] == "Analyst"
pages = {sec: [st.Page(f"modules/{p.file}", title=p.title(analyst), icon=p.icon, url_path=p.slug,
                       default=p.slug == "portfolio") for p in group]
         for sec, group in navigation_plan(analyst).items()}
navigation = st.navigation(pages)

with st.sidebar:
    ctx = context_or_stop()
    _, data_value, data_dot = data_source_chip(ctx)
    _, model_value, model_dot = model_chip(ctx)
    split = ctx.stage("split") or {}
    st.html(
        '<div class="cri-side">'
        f'<div class="k">Data</div><div><span class="dot" style="background:{data_dot}"></span>'
        f'{ui.escape(data_value)}</div>'
        f'<div class="k">Risk models</div><div><span class="dot" style="background:{model_dot}"></span>'
        f'{ui.escape(model_value)}</div>'
        + (f'<div class="k">Split</div><div>{ui.escape(str(split.get("sha256", ""))[:12])} · seed '
           f'{ui.escape(str(split.get("seed", "")))}</div>' if split and analyst else "")
        + f'<div class="k">Version</div><div>{ui.escape(__version__)} · PostgreSQL 18</div>'
        '<div class="k">Use</div><div>Analytical decision support. It does not approve or decline real '
        'applications.</div>'
        "</div>"
    )

navigation.run()
