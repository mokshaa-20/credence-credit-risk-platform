import streamlit as st

from credence.config import Settings
from credence.logging_config import configure_logging


st.set_page_config(page_title="Credence", layout="wide")

settings = Settings.from_environment()
logger = configure_logging(settings)
logger.info("Credence application started")

st.title(settings.app_name)
st.caption("AI-Powered Credit Risk and Loan Intelligence Platform")

st.info(
    "Phase 1 foundation is ready. Uploads, data processing, model predictions, "
    "and applicant reports will be added in later phases."
)

st.subheader("Project status")
st.write(f"Environment: **{settings.app_env}**")
st.write("Current phase: **Foundation**")
