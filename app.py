import hashlib
from dataclasses import asdict
from typing import Literal

import streamlit as st

from credence.config import DatabricksSettings, Settings
from credence.logging_config import configure_logging
from credence.services.csv_validation import validate_csv_upload
from credence.services.databricks_client import (
    DatabricksClient,
    DatabricksConnectionError,
)
from credence.services.file_validation import UploadValidationError
from credence.services.pdf_extraction import extract_pdf_text
from credence.services.volume_storage import (
    DuplicateUploadError,
    UploadMetadata,
    VolumeStorageService,
    VolumeUploadError,
)


st.set_page_config(page_title="Credence", layout="wide")

settings = Settings.from_environment()
logger = configure_logging(settings)
logger.info("Credence application started")


@st.cache_resource
def get_databricks_client(
    databricks_settings: DatabricksSettings,
) -> DatabricksClient:
    return DatabricksClient(databricks_settings)


def stage_upload(
    *,
    kind: Literal["csv", "pdf"],
    filename: str,
    mime_type: str | None,
    content: bytes,
    sha256_digest: str,
    confirmed_sha256: str | None = None,
) -> UploadMetadata:
    client = get_databricks_client(settings.databricks)
    client.test_connection()
    storage = VolumeStorageService(client, settings)
    metadata = storage.stage_validated_file(
        kind=kind,
        filename=filename,
        mime_type=mime_type,
        content=content,
        sha256_digest=sha256_digest,
        confirmed_sha256=confirmed_sha256,
    )
    staged_uploads = st.session_state.setdefault("staged_uploads", [])
    staged_uploads.append(asdict(metadata))
    return metadata


def show_staged_upload(metadata: UploadMetadata) -> None:
    st.success(f"File staged successfully. Upload ID: {metadata.upload_id}")
    st.caption(f"Uploaded at: {metadata.uploaded_at}")
    st.code(metadata.staged_path)


def render_staging_action(
    *,
    kind: Literal["csv", "pdf"],
    filename: str,
    mime_type: str | None,
    content: bytes,
    stage_key: str,
    pending_key: str,
    disabled: bool,
) -> None:
    sha256_digest = hashlib.sha256(content).hexdigest()
    pending = st.session_state.get(pending_key)
    if pending and pending["sha256"] != sha256_digest:
        st.session_state.pop(pending_key)
        pending = None
        st.info("The selected file changed. Review it before staging.")

    if pending is None:
        if st.button(
            "Stage validated CSV to Databricks"
            if kind == "csv"
            else "Stage this PDF to Databricks",
            key=stage_key,
            disabled=disabled,
        ):
            try:
                metadata = stage_upload(
                    kind=kind,
                    filename=filename,
                    mime_type=mime_type,
                    content=content,
                    sha256_digest=sha256_digest,
                )
            except DuplicateUploadError as exc:
                st.session_state[pending_key] = {
                    "sha256": sha256_digest,
                    "existing_upload": asdict(exc.existing_upload),
                }
                pending = st.session_state[pending_key]
            except (
                DatabricksConnectionError,
                UploadValidationError,
                VolumeUploadError,
            ) as exc:
                logger.warning("%s staging failed: %s", kind.upper(), exc)
                st.error(str(exc))
            else:
                show_staged_upload(metadata)

    pending = st.session_state.get(pending_key)
    if pending:
        existing_upload = pending["existing_upload"]
        st.warning(
            "An identical file has already been staged "
            f"(upload ID: {existing_upload['upload_id']})."
        )
        st.caption(
            f"Previous upload time: {existing_upload['uploaded_at']}. "
            "Confirm only if you intend to stage another copy."
        )
        confirm_column, cancel_column = st.columns(2)
        if confirm_column.button(
            "Confirm intentional re-upload",
            key=f"{stage_key}_confirm_duplicate",
            disabled=disabled,
        ):
            try:
                metadata = stage_upload(
                    kind=kind,
                    filename=filename,
                    mime_type=mime_type,
                    content=content,
                    sha256_digest=sha256_digest,
                    confirmed_sha256=pending["sha256"],
                )
            except (
                DatabricksConnectionError,
                UploadValidationError,
                VolumeUploadError,
            ) as exc:
                logger.warning("%s staging failed: %s", kind.upper(), exc)
                st.error(str(exc))
            else:
                st.session_state.pop(pending_key)
                show_staged_upload(metadata)
        if cancel_column.button(
            "Cancel duplicate upload",
            key=f"{stage_key}_cancel_duplicate",
        ):
            st.session_state.pop(pending_key)
            st.info("Duplicate upload cancelled.")


st.title(settings.app_name)
st.caption("AI-Powered Credit Risk and Loan Intelligence Platform")

st.info(
    "Files are validated in memory. They are sent to Databricks only after "
    "you choose to stage them."
)

with st.expander("Databricks connection and staging setup"):
    if settings.databricks.config_profile:
        st.caption(
            "Authentication profile: "
            f"`{settings.databricks.config_profile}`"
        )
    elif settings.databricks.host:
        st.caption(
            "Authentication will use supported environment-based Databricks "
            "credentials."
        )
    else:
        st.warning(
            "Set DATABRICKS_CONFIG_PROFILE or configure DATABRICKS_HOST and "
            "supported environment authentication in your local .env before "
            "connecting."
        )

    if not settings.databricks.target_is_configured:
        st.warning(
            "Set DATABRICKS_CATALOG, DATABRICKS_SCHEMA, and "
            "DATABRICKS_VOLUME in .env to enable staging."
        )
    else:
        st.caption(f"Configured Volume: `{settings.databricks.volume_root}`")

    if st.button("Test Databricks connection", key="test_databricks_connection"):
        try:
            connection = get_databricks_client(
                settings.databricks
            ).test_connection()
        except DatabricksConnectionError as exc:
            logger.warning("Databricks connection check failed: %s", exc)
            st.error(str(exc))
        else:
            st.success(
                f"Connected as {connection.user_name}; "
                "Unity Catalog target is accessible."
            )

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
        csv_content = csv_file.getvalue()
        try:
            applications = validate_csv_upload(
                filename=csv_file.name,
                mime_type=csv_file.type,
                content=csv_content,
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
            can_stage = (
                settings.databricks.authentication_is_configured
                and settings.databricks.target_is_configured
            )
            if not can_stage:
                st.caption(
                    "Configure Databricks authentication and Unity Catalog "
                    "settings to enable staging."
                )
            render_staging_action(
                kind="csv",
                filename=csv_file.name,
                mime_type=csv_file.type,
                content=csv_content,
                stage_key="stage_loan_application_csv",
                pending_key="pending_duplicate_csv",
                disabled=not can_stage,
            )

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
        can_stage = (
            settings.databricks.authentication_is_configured
            and settings.databricks.target_is_configured
        )
        for pdf_index, pdf_file in enumerate(pdf_files):
            st.text(pdf_file.name)
            pdf_content = pdf_file.getvalue()
            try:
                result = extract_pdf_text(
                    filename=pdf_file.name,
                    mime_type=pdf_file.type,
                    content=pdf_content,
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

                if not can_stage:
                    st.caption(
                        "Configure Databricks authentication and Unity Catalog "
                        "settings to enable staging."
                    )
                render_staging_action(
                    kind="pdf",
                    filename=pdf_file.name,
                    mime_type=pdf_file.type,
                    content=pdf_content,
                    stage_key=f"stage_financial_pdf_{pdf_index}",
                    pending_key=f"pending_duplicate_pdf_{pdf_index}",
                    disabled=not can_stage,
                )

if st.session_state.get("staged_uploads"):
    with st.expander("Files staged in this session"):
        st.dataframe(
            st.session_state["staged_uploads"],
            use_container_width=True,
            hide_index=True,
        )
