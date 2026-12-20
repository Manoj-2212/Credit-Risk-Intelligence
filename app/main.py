"""Streamlit entry point: python -m cri app   (or: streamlit run app/main.py)"""

from pathlib import Path

import streamlit as st

from cri import __version__
from cri.ui import components as ui
from cri.ui.data import context_or_stop
from cri.ui.registry import MODULES, SECTIONS
from cri.ui.theme import apply_base_style
from cri.ui.views.common import data_source_chip, model_chip

ASSETS = Path(__file__).parent / "assets"

st.set_page_config(page_title="Credit Risk Intelligence", page_icon=str(ASSETS / "mark.svg"),
                   layout="wide", initial_sidebar_state="expanded")
apply_base_style()
st.logo(str(ASSETS / "wordmark.svg"), size="large", icon_image=str(ASSETS / "mark.svg"))

pages = {"": [st.Page("modules/00_home.py", title="Overview", icon=":material/space_dashboard:", default=True)]}
for section in SECTIONS:
    pages[section] = [
        st.Page(f"modules/{m.number:02d}_{m.slug}.py", title=m.title, icon=m.icon, url_path=m.slug)
        for m in MODULES if m.section == section
    ]
navigation = st.navigation(pages)

with st.sidebar:
    ctx = context_or_stop()
    _, data_value, data_dot = data_source_chip(ctx)
    _, model_value, model_dot = model_chip(ctx)
    split = ctx.stage("split") or {}
    st.html(
        '<div class="cri-side">'
        f'<div class="k">Dataset</div><div class="v">{ui.escape(ctx.spec.name)}</div>'
        f'<div class="k">Data</div><div><span class="dot" style="background:{data_dot}"></span>'
        f'{ui.escape(data_value)}</div>'
        + (f'<div class="k">Split</div><div>{ui.escape(str(split.get("sha256", ""))[:12])} · seed '
           f'{ui.escape(str(split.get("seed", "")))}</div>' if split else "")
        + f'<div class="k">Models</div><div><span class="dot" style="background:{model_dot}"></span>'
        f'{ui.escape(model_value)}</div>'
        f'<div class="k">Version</div><div>{ui.escape(__version__)} · PostgreSQL 18</div>'
        "</div>"
    )

navigation.run()
