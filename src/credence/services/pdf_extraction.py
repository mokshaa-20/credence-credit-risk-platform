from dataclasses import dataclass

import pymupdf

from credence.services.file_validation import (
    UploadValidationError,
    validate_uploaded_file,
)


_PDF_MIME_TYPES = {
    "application/octet-stream",
    "application/pdf",
    "application/x-pdf",
}
_PDF_HEADER_SEARCH_BYTES = 1024


@dataclass(frozen=True)
class PdfExtractionResult:
    filename: str
    page_count: int
    text: str


def extract_pdf_text(
    *,
    filename: str,
    mime_type: str | None,
    content: bytes,
    max_size_bytes: int,
) -> PdfExtractionResult:
    validate_uploaded_file(
        filename=filename,
        mime_type=mime_type,
        content=content,
        expected_extension=".pdf",
        allowed_mime_types=_PDF_MIME_TYPES,
        max_size_bytes=max_size_bytes,
    )

    if b"%PDF-" not in content[:_PDF_HEADER_SEARCH_BYTES]:
        raise UploadValidationError(
            "The selected file does not have a valid PDF signature."
        )

    try:
        with pymupdf.open(stream=content, filetype="pdf") as document:
            if document.needs_pass:
                raise UploadValidationError(
                    "This PDF is password-protected. Remove its password and "
                    "upload it again."
                )
            if document.page_count == 0:
                raise UploadValidationError("The PDF contains no pages.")

            text = "\n\n".join(
                page.get_text("text") for page in document
            ).strip()
            return PdfExtractionResult(
                filename=filename,
                page_count=document.page_count,
                text=text,
            )
    except UploadValidationError:
        raise
    except pymupdf.FileDataError as exc:
        raise UploadValidationError(
            "The PDF is corrupted or cannot be opened."
        ) from exc
    except ValueError as exc:
        raise UploadValidationError(
            "The PDF is invalid or cannot be read."
        ) from exc
