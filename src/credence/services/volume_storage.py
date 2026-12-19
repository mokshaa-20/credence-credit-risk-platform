import hashlib
import io
import json
import logging
import re
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Literal

from databricks.sdk.errors import (
    DatabricksError,
    NotFound,
    PermissionDenied,
    Unauthenticated,
)

from credence.config import Settings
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
_PDF_MIME_TYPES = {
    "application/octet-stream",
    "application/pdf",
    "application/x-pdf",
}
_KIND_SETTINGS: dict[str, tuple[str, set[str]]] = {
    "csv": (".csv", _CSV_MIME_TYPES),
    "pdf": (".pdf", _PDF_MIME_TYPES),
}
_SAFE_NAME_PART = re.compile(r"[^A-Za-z0-9._-]+")
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_logger = logging.getLogger("credence")


class VolumeUploadError(RuntimeError):
    """Raised when uploading a validated file or its manifest fails."""


@dataclass(frozen=True)
class ExistingUpload:
    upload_id: str
    original_filename: str
    staged_path: str
    uploaded_at: str
    kind: Literal["csv", "pdf"]
    sha256: str


class DuplicateUploadError(VolumeUploadError):
    def __init__(self, existing_upload: ExistingUpload) -> None:
        self.existing_upload = existing_upload
        super().__init__("An identical file has already been staged.")


@dataclass(frozen=True)
class UploadMetadata:
    upload_id: str
    original_filename: str
    staged_path: str
    mime_type: str
    size_bytes: int
    sha256: str
    uploaded_at: str
    kind: Literal["csv", "pdf"]
    metadata_path: str


def _safe_remote_filename(filename: str, expected_extension: str) -> str:
    basename = filename.replace("\\", "/").rsplit("/", maxsplit=1)[-1]
    stem = basename[: -len(expected_extension)]
    safe_stem = _SAFE_NAME_PART.sub("_", stem).strip("._-")[:100]
    if not safe_stem:
        safe_stem = "upload"
    return f"{safe_stem}{expected_extension}"


class VolumeStorageService:
    def __init__(self, databricks_client: Any, settings: Settings) -> None:
        self._workspace = databricks_client.workspace
        self._settings = settings

    def stage_validated_file(
        self,
        *,
        kind: Literal["csv", "pdf"],
        filename: str,
        mime_type: str | None,
        content: bytes,
        sha256_digest: str | None = None,
        confirmed_sha256: str | None = None,
    ) -> UploadMetadata:
        extension, allowed_mime_types = _KIND_SETTINGS[kind]
        max_size_mb = (
            self._settings.max_csv_size_mb
            if kind == "csv"
            else self._settings.max_pdf_size_mb
        )
        validate_uploaded_file(
            filename=filename,
            mime_type=mime_type,
            content=content,
            expected_extension=extension,
            allowed_mime_types=allowed_mime_types,
            max_size_bytes=max_size_mb * 1024 * 1024,
        )
        if kind == "pdf" and b"%PDF-" not in content[:1024]:
            raise UploadValidationError(
                "The selected file does not have a valid PDF signature."
            )

        target = self._settings.databricks
        if not target.target_is_configured:
            raise VolumeUploadError(
                "Configure DATABRICKS_CATALOG, DATABRICKS_SCHEMA, and "
                "DATABRICKS_VOLUME before staging files."
            )

        actual_sha256 = hashlib.sha256(content).hexdigest()
        if sha256_digest is not None and sha256_digest != actual_sha256:
            raise UploadValidationError(
                "The uploaded file changed after its SHA-256 was calculated. "
                "Select it again before staging."
            )
        if confirmed_sha256 is not None and confirmed_sha256 != actual_sha256:
            raise UploadValidationError(
                "The selected file no longer matches the duplicate that was "
                "confirmed. Review it and try again."
            )

        existing_upload = self._find_existing_upload(actual_sha256)
        if existing_upload is not None and confirmed_sha256 != actual_sha256:
            raise DuplicateUploadError(existing_upload)

        upload_id = uuid.uuid4().hex
        remote_name = _safe_remote_filename(filename, extension)
        subdirectory = "csv" if kind == "csv" else "pdf"
        staged_directory = f"{target.volume_root}/uploads/{subdirectory}"
        staged_path = f"{staged_directory}/{upload_id}_{remote_name}"
        metadata_directory = f"{target.volume_root}/metadata/uploads"
        metadata_path = f"{metadata_directory}/{upload_id}.json"
        uploaded_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        metadata = UploadMetadata(
            upload_id=upload_id,
            original_filename=filename,
            staged_path=staged_path,
            mime_type=(mime_type or "").split(";", maxsplit=1)[0].strip().lower(),
            size_bytes=len(content),
            sha256=actual_sha256,
            uploaded_at=uploaded_at,
            kind=kind,
            metadata_path=metadata_path,
        )

        try:
            self._workspace.files.create_directory(
                directory_path=staged_directory
            )
            self._workspace.files.create_directory(
                directory_path=metadata_directory
            )
            self._workspace.files.upload(
                file_path=staged_path,
                contents=io.BytesIO(content),
                overwrite=False,
            )
        except Unauthenticated as exc:
            raise VolumeUploadError(
                "Databricks authentication expired or is invalid. Sign in "
                "again with the configured CLI profile."
            ) from exc
        except PermissionDenied as exc:
            raise VolumeUploadError(
                "Databricks denied the upload. Check USE CATALOG, USE SCHEMA, "
                "and WRITE VOLUME permissions."
            ) from exc
        except NotFound as exc:
            raise VolumeUploadError(
                "The configured Unity Catalog Volume or upload path was not "
                "found. Check the Volume settings."
            ) from exc
        except (DatabricksError, OSError, ValueError) as exc:
            raise VolumeUploadError(
                "The file could not be staged in the Unity Catalog Volume. "
                "Check WRITE VOLUME permission and confirm the Volume is "
                "available."
            ) from exc

        try:
            manifest = json.dumps(asdict(metadata), ensure_ascii=True).encode(
                "utf-8"
            )
            self._workspace.files.upload(
                file_path=metadata_path,
                contents=io.BytesIO(manifest),
                overwrite=False,
            )
        except Unauthenticated as exc:
            message = (
                "The file bytes were staged, but authentication failed while "
                "writing the metadata manifest."
            )
            _logger.error(
                "%s upload_id=%s kind=%s", message, upload_id, kind
            )
            raise VolumeUploadError(
                f"{message} Sign in again and provide upload ID {upload_id} "
                "to the workspace owner."
            ) from exc
        except PermissionDenied as exc:
            message = (
                "The file bytes were staged, but Databricks denied writing "
                "the metadata manifest."
            )
            _logger.error(
                "%s upload_id=%s kind=%s", message, upload_id, kind
            )
            raise VolumeUploadError(
                f"{message} Check WRITE VOLUME permission and provide upload "
                f"ID {upload_id} to the workspace owner."
            ) from exc
        except NotFound as exc:
            _logger.error(
                "Upload bytes staged but metadata path was not found; "
                "upload_id=%s kind=%s",
                upload_id,
                kind,
            )
            raise VolumeUploadError(
                "The file bytes were staged, but the metadata path was not "
                f"found. Provide upload ID {upload_id} to the workspace owner."
            ) from exc
        except (DatabricksError, OSError, ValueError) as exc:
            _logger.error(
                "Upload bytes staged but metadata manifest failed; "
                "upload_id=%s kind=%s",
                upload_id,
                kind,
            )
            raise VolumeUploadError(
                "The file bytes were staged, but its metadata manifest could "
                "not be written. Contact the workspace owner and provide "
                f"upload ID {upload_id}."
            ) from exc

        _logger.info(
            "Staged file in Unity Catalog Volume; upload_id=%s kind=%s "
            "size_bytes=%d",
            upload_id,
            kind,
            len(content),
        )
        return metadata

    def _find_existing_upload(self, sha256_digest: str) -> ExistingUpload | None:
        metadata_directory = (
            f"{self._settings.databricks.volume_root}/metadata/uploads"
        )
        try:
            entries = list(
                self._workspace.files.list_directory_contents(
                    directory_path=metadata_directory
                )
            )
        except NotFound:
            return None
        except Unauthenticated as exc:
            raise VolumeUploadError(
                "Databricks authentication failed while checking previous "
                "uploads. Sign in again with the configured CLI profile."
            ) from exc
        except PermissionDenied as exc:
            raise VolumeUploadError(
                "Databricks denied access to upload manifests. Check READ "
                "VOLUME permission."
            ) from exc
        except (DatabricksError, OSError, ValueError) as exc:
            raise VolumeUploadError(
                "Previously staged uploads could not be checked. No file was "
                "staged; verify Volume access and retry."
            ) from exc

        for entry in entries:
            if entry.is_directory:
                continue
            manifest_path = entry.path
            if manifest_path is None:
                raise VolumeUploadError(
                    "A Volume upload-manifest entry has no file path. "
                    "Duplicate detection stopped without staging the file."
                )
            if not manifest_path.lower().endswith(".json"):
                continue

            try:
                response = self._workspace.files.download(
                    file_path=manifest_path
                )
                if response.contents is None:
                    raise VolumeUploadError(
                        "A previous upload manifest could not be read. "
                        "Duplicate detection stopped without staging the file."
                    )
                manifest_content = response.contents.read()
                response.contents.close()
            except Unauthenticated as exc:
                raise VolumeUploadError(
                    "Databricks authentication failed while reading upload "
                    "manifests. Sign in again and retry."
                ) from exc
            except PermissionDenied as exc:
                raise VolumeUploadError(
                    "Databricks denied access to an upload manifest. Check "
                    "READ VOLUME permission."
                ) from exc
            except (DatabricksError, OSError, ValueError) as exc:
                raise VolumeUploadError(
                    "A previous upload manifest could not be read. Duplicate "
                    "detection stopped without staging the file."
                ) from exc

            try:
                manifest = json.loads(manifest_content.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise VolumeUploadError(
                    "A previous upload manifest is invalid. Duplicate "
                    "detection stopped without staging the file."
                ) from exc

            if not isinstance(manifest, dict):
                raise VolumeUploadError(
                    "A previous upload manifest is invalid. Duplicate "
                    "detection stopped without staging the file."
                )
            manifest_sha256 = manifest.get("sha256")
            if not isinstance(manifest_sha256, str) or not _SHA256_PATTERN.fullmatch(
                manifest_sha256
            ):
                raise VolumeUploadError(
                    "A previous upload manifest has no valid SHA-256. "
                    "Duplicate detection stopped without staging the file."
                )
            if manifest_sha256 != sha256_digest:
                continue

            values = (
                manifest.get("upload_id"),
                manifest.get("original_filename"),
                manifest.get("staged_path"),
                manifest.get("uploaded_at"),
                manifest.get("kind"),
            )
            if not all(isinstance(value, str) and value for value in values):
                raise VolumeUploadError(
                    "A matching upload manifest is incomplete. Duplicate "
                    "detection stopped without staging the file."
                )
            kind = manifest["kind"]
            if kind not in {"csv", "pdf"}:
                raise VolumeUploadError(
                    "A matching upload manifest has an unknown file type. "
                    "Duplicate detection stopped without staging the file."
                )
            return ExistingUpload(
                upload_id=manifest["upload_id"],
                original_filename=manifest["original_filename"],
                staged_path=manifest["staged_path"],
                uploaded_at=manifest["uploaded_at"],
                kind=kind,
                sha256=manifest_sha256,
            )

        return None
