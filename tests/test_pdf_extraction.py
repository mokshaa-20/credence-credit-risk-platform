import pymupdf
import pytest

from credence.services.file_validation import UploadValidationError
from credence.services.pdf_extraction import (
    PdfExtractionResult,
    extract_pdf_text,
)


def make_pdf(text: str = "Synthetic applicant document.") -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    if text:
        page.insert_text((72, 72), text)
    content = document.tobytes()
    document.close()
    return content


def extract(
    content: bytes,
    *,
    filename: str = "financial-statement.pdf",
    mime_type: str | None = "application/pdf",
    max_size_bytes: int = 1024 * 1024,
) -> PdfExtractionResult:
    return extract_pdf_text(
        filename=filename,
        mime_type=mime_type,
        content=content,
        max_size_bytes=max_size_bytes,
    )


def test_extracts_text_from_synthetic_pdf():
    result = extract(make_pdf())

    assert result.page_count == 1
    assert "Synthetic applicant document." in result.text


def test_valid_pdf_without_selectable_text_returns_empty_text():
    result = extract(make_pdf(text=""))

    assert result.page_count == 1
    assert result.text == ""


def test_rejects_empty_corrupt_wrong_type_and_oversized_pdfs():
    with pytest.raises(UploadValidationError, match="empty"):
        extract(b"")

    with pytest.raises(UploadValidationError, match="signature"):
        extract(b"not a pdf")

    with pytest.raises(UploadValidationError, match="corrupted"):
        extract(b"%PDF-1.7\nnot a valid PDF document")

    with pytest.raises(UploadValidationError, match="MIME type"):
        extract(make_pdf(), mime_type="text/plain")

    with pytest.raises(UploadValidationError, match="too large"):
        extract(make_pdf(), max_size_bytes=10)


def test_rejects_password_protected_pdf():
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "Protected synthetic document.")
    content = document.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw="owner-secret",
        user_pw="user-secret",
    )
    document.close()

    with pytest.raises(UploadValidationError, match="password-protected"):
        extract(content)


def test_accepts_generic_mime_only_for_content_with_pdf_signature():
    result = extract(make_pdf(), mime_type="application/octet-stream")

    assert result.page_count == 1
