import csv
import io
import json
from pathlib import Path
from typing import Any

import pandas as pd

from credence.config import PROJECT_ROOT
from credence.services.file_validation import (
    UploadValidationError,
    validate_uploaded_file,
)


_CSV_MIME_TYPES = {
    "application/csv",
    "application/octet-stream",
    "application/vnd.ms-excel",
    "text/csv",
    "text/plain",
}
_SCHEMA_PATH = PROJECT_ROOT / "schemas" / "loan_application.schema.json"


def _required_columns(schema_path: Path = _SCHEMA_PATH) -> list[str]:
    try:
        schema: Any = json.loads(schema_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Unable to load CSV input schema: {schema_path}") from exc

    required = schema.get("required_columns") if isinstance(schema, dict) else None
    if (
        not isinstance(required, list)
        or not required
        or not all(isinstance(column, str) and column.strip() for column in required)
    ):
        raise RuntimeError(
            f"CSV input schema must define a non-empty required_columns list: "
            f"{schema_path}"
        )
    return required


def validate_csv_upload(
    *,
    filename: str,
    mime_type: str | None,
    content: bytes,
    max_size_bytes: int,
) -> pd.DataFrame:
    validate_uploaded_file(
        filename=filename,
        mime_type=mime_type,
        content=content,
        expected_extension=".csv",
        allowed_mime_types=_CSV_MIME_TYPES,
        max_size_bytes=max_size_bytes,
    )

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise UploadValidationError(
            "CSV must be a UTF-8 encoded text file."
        ) from exc

    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        headers = next(reader, None)
        if not headers or not any(header.strip() for header in headers):
            raise UploadValidationError("CSV has no header row.")

        headers = [header.strip() for header in headers]
        normalized_headers = [header.casefold() for header in headers]
        if any(not header for header in headers):
            raise UploadValidationError("CSV contains a blank column name.")
        if len(set(normalized_headers)) != len(normalized_headers):
            raise UploadValidationError(
                "CSV contains duplicate column names (ignoring letter case)."
            )

        required_columns = _required_columns()
        missing = [
            column
            for column in required_columns
            if column.casefold() not in normalized_headers
        ]
        if missing:
            raise UploadValidationError(
                "CSV is missing required columns: " + ", ".join(missing)
            )

        records: list[dict[str, str]] = []
        for line_number, row in enumerate(reader, start=2):
            if not row or all(not value.strip() for value in row):
                continue
            if len(row) != len(headers):
                raise UploadValidationError(
                    f"CSV row {line_number} has {len(row)} values; "
                    f"expected {len(headers)}."
                )
            records.append(dict(zip(headers, row, strict=True)))
    except csv.Error as exc:
        raise UploadValidationError(
            f"CSV formatting is invalid: {exc}."
        ) from exc

    if not records:
        raise UploadValidationError("CSV contains headers but no data rows.")

    return pd.DataFrame(records, columns=headers, dtype=str)
