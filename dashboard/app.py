"""Dashboard. Start it from the project folder: uv run streamlit run dashboard/app.py"""

import streamlit as st
import ui

from pricing import service

st.set_page_config(page_title=ui.NAME, layout="wide", initial_sidebar_state="collapsed")
st.html(ui.CSS)

pages = [
    st.Page("views/prices.py", title="This week's prices", url_path="prices", default=True),
    st.Page("views/product.py", title="Product", url_path="product"),
    st.Page("views/evidence.py", title="Does it work?", url_path="evidence"),
    st.Page("views/how.py", title="How it works", url_path="how"),
]
page = st.navigation(pages, position="hidden")
with st.container(key="header", horizontal=True, vertical_alignment="center", gap="small"):
    st.html(f'<p class="brand">{ui.NAME}</p>', width="content")
    for entry in pages:
        st.page_link(entry)
try:
    service.load()
    service.clean_history()
except service.NotReady as problem:
    st.title("The data is not ready")
    st.write(str(problem))
else:
    page.run()
ui.html(ui.FOOTER, "page-footer")
