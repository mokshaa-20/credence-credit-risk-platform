import hashlib
import io
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Literal

import pytest
from databricks.sdk.errors import PermissionDenied

from credence.config import DatabricksSettings, Settings
from credence.services.file_validation import UploadValidationError
from credence.services.volume_storage import (
    DuplicateUploadError,
    VolumeStorageService,
    VolumeUploadError,
)


def make_settings(
    *,
    max_csv_size_mb: int = 1,
    max_pdf_size_mb: int = 1,
) -> Settings:
    return Settings(
        app_name="Credence",
        app_env="test",
        log_level="INFO",
        data_dir=Path("data"),
        reports_dir=Path("reports"),
        max_csv_size_mb=max_csv_size_mb,
        max_pdf_size_mb=max_pdf_size_mb,
        databricks=DatabricksSettings(
            host="https://workspace.example.com",
            config_profile="credence-test",
            catalog="main",
            schema="credence_dev",
            volume="uploads",
            bronze_table="bronze_loan_applications",
        ),
    )


def make_storage(files: SimpleNamespace) -> VolumeStorageService:
    if not hasattr(files, "list_directory_contents"):
        files.list_directory_contents = lambda **_: iter([])
    client = SimpleNamespace(workspace=SimpleNamespace(files=files))
    return VolumeStorageService(client, make_settings())


def test_stages_csv_and_writes_separate_metadata_manifest(caplog: pytest.LogCaptureFixture):
    uploaded: dict[str, bytes] = {}

    def record_upload(*, file_path: str, contents: io.BytesIO, overwrite: bool):
        assert overwrite is False
        uploaded[file_path] = contents.read()

    files = SimpleNamespace(
        create_directory=lambda **_: None,
        upload=record_upload,
    )
    storage = make_storage(files)
    contents = b"synthetic financial data"

    with caplog.at_level(logging.INFO, logger="credence"):
        metadata = storage.stage_validated_file(
            kind="csv",
            filename=r"..\private data.csv",
            mime_type="text/csv",
            content=contents,
        )

    assert metadata.original_filename == r"..\private data.csv"
    assert metadata.staged_path.startswith(
        "/Volumes/main/credence_dev/uploads/uploads/csv/"
    )
    assert "/" not in metadata.staged_path.rsplit("/", maxsplit=1)[-1]
    assert ".." not in metadata.staged_path.rsplit("/", maxsplit=1)[-1]
    assert uploaded[metadata.staged_path] == contents
    manifest = json.loads(uploaded[metadata.metadata_path])
    assert manifest["upload_id"] == metadata.upload_id
    assert manifest["original_filename"] == r"..\private data.csv"
    assert manifest["mime_type"] == "text/csv"
    assert manifest["size_bytes"] == len(contents)
    assert manifest["sha256"] == hashlib.sha256(contents).hexdigest()
    assert manifest["kind"] == "csv"
    assert metadata.uploaded_at.endswith("+00:00")
    assert "synthetic financial data" not in caplog.text
    assert r"..\private data.csv" not in caplog.text


def test_new_uploads_use_distinct_paths_and_never_overwrite():
    uploaded_paths: list[str] = []

    def record_upload(*, file_path: str, contents: io.BytesIO, overwrite: bool):
        assert overwrite is False
        uploaded_paths.append(file_path)
        contents.read()

    storage = make_storage(
        SimpleNamespace(
            create_directory=lambda **_: None,
            upload=record_upload,
        )
    )

    first = storage.stage_validated_file(
        kind="csv",
        filename="applications.csv",
        mime_type="text/csv",
        content=b"one",
    )
    second = storage.stage_validated_file(
        kind="csv",
        filename="applications.csv",
        mime_type="text/csv",
        content=b"two",
    )

    assert first.staged_path != second.staged_path
    assert len(uploaded_paths) == 4
    assert all(path in uploaded_paths for path in (first.staged_path, second.staged_path))


def test_identical_upload_is_rejected_before_staging():
    contents = b"identical file contents"
    digest = hashlib.sha256(contents).hexdigest()
    existing_manifest = {
        "upload_id": "previous-upload",
        "original_filename": "previous.csv",
        "staged_path": "/Volumes/main/credence_dev/uploads/csv/previous.csv",
        "uploaded_at": "2025-01-01T00:00:00+00:00",
        "kind": "csv",
        "sha256": digest,
    }
    files = SimpleNamespace(
        list_directory_contents=lambda **_: iter(
            [SimpleNamespace(is_directory=False, path="/metadata/previous.json")]
        ),
        download=lambda **_: SimpleNamespace(
            contents=io.BytesIO(json.dumps(existing_manifest).encode("utf-8"))
        ),
        create_directory=lambda **_: pytest.fail("unexpected directory call"),
        upload=lambda **_: pytest.fail("duplicate must not be staged"),
    )
    storage = make_storage(files)

    with pytest.raises(DuplicateUploadError) as error:
        storage.stage_validated_file(
            kind="csv",
            filename="applications.csv",
            mime_type="text/csv",
            content=contents,
        )

    assert error.value.existing_upload.upload_id == "previous-upload"
    assert error.value.existing_upload.sha256 == digest


def test_confirmed_duplicate_gets_new_id_and_never_overwrites():
    contents = b"intentional repeat"
    digest = hashlib.sha256(contents).hexdigest()
    existing_manifest = {
        "upload_id": "previous-upload",
        "original_filename": "applications.csv",
        "staged_path": "/Volumes/main/credence_dev/uploads/csv/old.csv",
        "uploaded_at": "2025-01-01T00:00:00+00:00",
        "kind": "csv",
        "sha256": digest,
    }
    uploaded_paths: list[str] = []

    def record_upload(
        *, file_path: str, contents: io.BytesIO, overwrite: bool
    ) -> None:
        assert overwrite is False
        uploaded_paths.append(file_path)
        contents.read()

    files = SimpleNamespace(
        list_directory_contents=lambda **_: iter(
            [SimpleNamespace(is_directory=False, path="/metadata/previous.json")]
        ),
        download=lambda **_: SimpleNamespace(
            contents=io.BytesIO(json.dumps(existing_manifest).encode("utf-8"))
        ),
        create_directory=lambda **_: None,
        upload=record_upload,
    )
    storage = make_storage(files)

    metadata = storage.stage_validated_file(
        kind="csv",
        filename="applications.csv",
        mime_type="text/csv",
        content=contents,
        sha256_digest=digest,
        confirmed_sha256=digest,
    )

    assert metadata.upload_id != "previous-upload"
    assert metadata.staged_path != existing_manifest["staged_path"]
    assert len(uploaded_paths) == 2
    assert metadata.staged_path in uploaded_paths
    assert metadata.metadata_path in uploaded_paths


def test_stale_duplicate_confirmation_is_rejected_before_remote_calls():
    files = SimpleNamespace(
        list_directory_contents=lambda **_: pytest.fail(
            "stale confirmation must be rejected before lookup"
        ),
        create_directory=lambda **_: pytest.fail("unexpected directory call"),
        upload=lambda **_: pytest.fail("unexpected upload call"),
    )
    storage = make_storage(files)
    original_digest = hashlib.sha256(b"original").hexdigest()

    with pytest.raises(UploadValidationError, match="changed after"):
        storage.stage_validated_file(
            kind="csv",
            filename="applications.csv",
            mime_type="text/csv",
            content=b"changed",
            sha256_digest=original_digest,
            confirmed_sha256=original_digest,
        )


def test_stages_pdf_in_its_own_directory():
    uploaded: dict[str, bytes] = {}

    def record_upload(
        *, file_path: str, contents: io.BytesIO, overwrite: bool
    ) -> None:
        assert overwrite is False
        uploaded[file_path] = contents.read()

    storage = make_storage(
        SimpleNamespace(
            create_directory=lambda **_: None,
            upload=record_upload,
        )
    )
    contents = b"%PDF-1.7\nsynthetic pdf payload"

    metadata = storage.stage_validated_file(
        kind="pdf",
        filename="statement.pdf",
        mime_type="application/pdf",
        content=contents,
    )

    assert "/uploads/pdf/" in metadata.staged_path
    assert uploaded[metadata.staged_path] == contents
    assert json.loads(uploaded[metadata.metadata_path])["kind"] == "pdf"


@pytest.mark.parametrize(
    ("kind", "filename", "mime_type", "content", "message"),
    [
        ("csv", "data.txt", "text/csv", b"data", "must end in .csv"),
        ("csv", "data.csv", "application/pdf", b"data", "MIME type"),
        ("pdf", "data.pdf", "application/pdf", b"not a PDF", "signature"),
    ],
)
def test_rejects_invalid_files_before_remote_calls(
    kind: Literal["csv", "pdf"],
    filename: str,
    mime_type: str,
    content: bytes,
    message: str,
):
    files = SimpleNamespace(
        create_directory=lambda **_: pytest.fail("unexpected directory call"),
        upload=lambda **_: pytest.fail("unexpected upload call"),
    )
    storage = make_storage(files)

    with pytest.raises(UploadValidationError, match=message):
        storage.stage_validated_file(
            kind=kind,
            filename=filename,
            mime_type=mime_type,
            content=content,
        )


def test_reports_remote_permission_failure_without_file_contents():
    def fail_upload(**_):
        raise PermissionDenied("permission denied")

    files = SimpleNamespace(
        create_directory=lambda **_: None,
        upload=fail_upload,
    )
    storage = make_storage(files)

    with pytest.raises(VolumeUploadError, match="WRITE VOLUME"):
        storage.stage_validated_file(
            kind="csv",
            filename="applications.csv",
            mime_type="text/csv",
            content=b"private applicant data",
        )


def test_reports_when_manifest_fails_after_file_bytes_are_staged():
    upload_paths: list[str] = []

    def fail_manifest(*, file_path: str, contents: io.BytesIO, overwrite: bool):
        assert overwrite is False
        contents.read()
        upload_paths.append(file_path)
        if file_path.endswith(".json"):
            raise PermissionDenied("metadata write denied")

    storage = make_storage(
        SimpleNamespace(
            create_directory=lambda **_: None,
            upload=fail_manifest,
        )
    )

    with pytest.raises(VolumeUploadError, match="bytes were staged"):
        storage.stage_validated_file(
            kind="csv",
            filename="applications.csv",
            mime_type="text/csv",
            content=b"private applicant data",
        )

    assert len(upload_paths) == 2
    assert upload_paths[0].endswith(".csv")
    assert upload_paths[1].endswith(".json")
