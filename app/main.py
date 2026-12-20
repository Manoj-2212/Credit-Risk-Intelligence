"""Streamlit entry point: python -m p2plus app   (or: streamlit run app/main.py)"""

from pathlib import Path

import streamlit as st

from p2plus import __version__
from p2plus.ui import components as ui
from p2plus.ui.data import context_or_stop
from p2plus.ui.registry import MODULES, SECTIONS
from p2plus.ui.theme import apply_base_style

st.set_page_config(page_title="P2+ Credit Risk Intelligence", page_icon=":material/account_balance:",
                   layout="wide", initial_sidebar_state="expanded")
apply_base_style()
st.logo(str(Path(__file__).parent / "assets" / "wordmark.svg"), size="large")

pages = {"Overview": [st.Page("modules/00_home.py", title="Overview", icon=":material/dashboard:", default=True)]}
for section in SECTIONS:
    pages[section] = [
        st.Page(f"modules/{m.number:02d}_{m.slug}.py", title=m.title, icon=m.icon, url_path=m.slug)
        for m in MODULES if m.section == section
    ]
navigation = st.navigation(pages)

with st.sidebar:
    ctx = context_or_stop()
    st.html(f'<div class="p2-eyebrow">Active dataset</div><div class="p2-caption">{ui.escape(ctx.spec.name)}</div>')
    ingest = ctx.stage("ingest")
    if ingest is None:
        st.html(ui.badge("neutral", "No data loaded"))
    elif ingest.get("source_kind") == "synthetic":
        st.html(ui.badge("warning", "Synthetic data"))
    else:
        st.html(ui.badge("pass", "UCI source data"))
    st.caption("Final evaluation not yet run. No model results exist.")
    st.caption(f"Version {__version__}")

navigation.run()
