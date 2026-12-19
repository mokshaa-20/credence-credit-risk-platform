from collections.abc import Collection


class UploadValidationError(ValueError):
    """Raised when an uploaded file fails an input validation check."""


def validate_uploaded_file(
    *,
    filename: str,
    mime_type: str | None,
    content: bytes,
    expected_extension: str,
    allowed_mime_types: Collection[str],
    max_size_bytes: int,
) -> None:
    if not filename.lower().endswith(expected_extension.lower()):
        raise UploadValidationError(
            f"Choose a {expected_extension} file. The selected filename "
            f"must end in {expected_extension}."
        )

    if len(content) > max_size_bytes:
        max_size_mb = max_size_bytes / (1024 * 1024)
        raise UploadValidationError(
            f"File is too large. The maximum size is {max_size_mb:g} MB."
        )

    if not content:
        raise UploadValidationError("The uploaded file is empty.")

    normalized_mime_type = (mime_type or "").split(";", maxsplit=1)[0].strip().lower()
    if normalized_mime_type not in allowed_mime_types:
        raise UploadValidationError(
            "The file's MIME type is missing or unsupported. "
            f"Received: {normalized_mime_type or 'unknown'}."
        )
