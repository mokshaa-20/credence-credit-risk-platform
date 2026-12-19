import streamlit as st

from credence.config import Settings
from credence.logging_config import configure_logging
from credence.services.csv_validation import validate_csv_upload
from credence.services.file_validation import UploadValidationError
from credence.services.pdf_extraction import extract_pdf_text


st.set_page_config(page_title="Credence", layout="wide")

settings = Settings.from_environment()
logger = configure_logging(settings)
logger.info("Credence application started")

st.title(settings.app_name)
st.caption("AI-Powered Credit Risk and Loan Intelligence Platform")

st.info("Uploaded files are validated in memory and are not saved to disk.")

csv_tab, pdf_tab = st.tabs(["Loan application CSV", "Financial document PDFs"])

with csv_tab:
    st.subheader("Upload loan applications")
    st.caption(
        "Required columns are defined in "
        "`schemas/loan_application.schema.json`. "
        f"Maximum file size: {settings.max_csv_size_mb} MB."
    )
    csv_file = st.file_uploader(
        "Choose a CSV file",
        type=["csv"],
        accept_multiple_files=False,
        key="loan_application_csv",
    )

    if csv_file is None:
        st.caption("Select a CSV file to validate its type, size, and columns.")
    else:
        try:
            applications = validate_csv_upload(
                filename=csv_file.name,
                mime_type=csv_file.type,
                content=csv_file.getvalue(),
                max_size_bytes=settings.max_csv_size_mb * 1024 * 1024,
            )
        except UploadValidationError as exc:
            logger.warning("CSV upload rejected: %s", exc)
            st.error(str(exc))
        else:
            st.success(
                f"CSV validated: {len(applications)} data rows and "
                f"{len(applications.columns)} columns."
            )
            st.dataframe(applications, use_container_width=True)

with pdf_tab:
    st.subheader("Upload financial documents")
    st.caption(
        "PDF text is extracted for your review only; files are not retained. "
        f"Maximum file size: {settings.max_pdf_size_mb} MB per file."
    )
    pdf_files = st.file_uploader(
        "Choose one or more PDF files",
        type=["pdf"],
        accept_multiple_files=True,
        key="financial_document_pdfs",
    )

    if not pdf_files:
        st.caption("Select PDF files to validate and extract their text.")
    else:
        for pdf_index, pdf_file in enumerate(pdf_files):
            st.markdown(f"**{pdf_file.name}**")
            try:
                result = extract_pdf_text(
                    filename=pdf_file.name,
                    mime_type=pdf_file.type,
                    content=pdf_file.getvalue(),
                    max_size_bytes=settings.max_pdf_size_mb * 1024 * 1024,
                )
            except UploadValidationError as exc:
                logger.warning("PDF upload rejected: %s", exc)
                st.error(str(exc))
            else:
                st.success(
                    f"PDF validated: {result.page_count} page(s). "
                    "Extracted text is ready for review."
                )
                if result.text:
                    st.text_area(
                        f"Extracted text: {result.filename}",
                        value=result.text,
                        height=240,
                        disabled=True,
                        key=f"extracted_text_{pdf_index}",
                    )
                else:
                    st.warning(
                        "No selectable text was found. This may be a scanned "
                        "document; OCR is not included in this phase."
                    )
