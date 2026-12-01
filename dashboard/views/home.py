"""Home: the start page. Placeholder until build step 3 (docs/dashboard_design.md, "Home")."""

import streamlit as st

st.title("Compare cars on what happens after you buy.")
st.write("Fuel costs where you live, every recall, and an honest recall outlook, from EPA, NHTSA and EIA data.")
if st.button("Browse cars", type="primary"):
    st.switch_page("views/explore.py")
