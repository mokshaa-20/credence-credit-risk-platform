import pytest
import pandas as pd

from credence.services.csv_validation import validate_csv_upload
from credence.services.file_validation import UploadValidationError


VALID_CSV = (
    "applicant_id,annual_income,loan_amount,loan_term_months\n"
    "A-001,64000,12000,36\n"
    "A-002,72000,18000,48\n"
).encode("utf-8")


def validate(
    content: bytes = VALID_CSV,
    *,
    filename: str = "applications.csv",
    mime_type: str | None = "text/csv",
    max_size_bytes: int = 1024,
) -> pd.DataFrame:
    return validate_csv_upload(
        filename=filename,
        mime_type=mime_type,
        content=content,
        max_size_bytes=max_size_bytes,
    )


def test_valid_csv_returns_rows_as_text():
    frame = validate()

    assert len(frame) == 2
    assert frame.loc[0, "applicant_id"] == "A-001"
    assert frame.loc[0, "annual_income"] == "64000"


def test_required_columns_are_case_insensitive_and_trimmed():
    content = (
        " Applicant_ID , ANNUAL_INCOME, loan_amount, loan_term_months\n"
        "A-001,64000,12000,36\n"
    ).encode("utf-8")

    frame = validate(content)

    assert frame.columns.tolist() == [
        "Applicant_ID",
        "ANNUAL_INCOME",
        "loan_amount",
        "loan_term_months",
    ]


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", "empty"),
        (
            b"applicant_id,annual_income\nA-001,64000\n",
            "missing required columns",
        ),
        (
            b"applicant_id,annual_income,loan_amount,loan_term_months\n",
            "no data rows",
        ),
        (
            b"applicant_id,annual_income,loan_amount,loan_term_months\n"
            b"A-001,64000\n",
            "row 2 has 2 values",
        ),
        (
            b'applicant_id,annual_income,loan_amount,loan_term_months\n'
            b'A-001,"64000,12000,36\n',
            "CSV formatting is invalid",
        ),
        (
            b"applicant_id,annual_income,loan_amount,loan_term_months,"
            b"ANNUAL_INCOME\nA-001,1,2,3,4\n",
            "duplicate column names",
        ),
        (b"\xff\xfe", "UTF-8"),
    ],
)
def test_invalid_csv_content_is_rejected(content: bytes, message: str):
    with pytest.raises(UploadValidationError, match=message):
        validate(content)


def test_rejects_wrong_extension_mime_and_oversized_csv():
    with pytest.raises(UploadValidationError, match="must end in .csv"):
        validate(filename="applications.txt")

    with pytest.raises(UploadValidationError, match="MIME type"):
        validate(mime_type="application/pdf")

    with pytest.raises(UploadValidationError, match="too large"):
        validate(max_size_bytes=10)
