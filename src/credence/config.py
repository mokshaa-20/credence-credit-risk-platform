import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[2]
_SUPPORTED_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
_SAFE_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _configured_path(value: str, default: str) -> Path:
    path = Path(value or default).expanduser()
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path.resolve()


def _positive_int(name: str, default: int) -> int:
    value = os.getenv(name, str(default)).strip()
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive whole number") from exc
    if parsed <= 0:
        raise ValueError(f"{name} must be a positive whole number")
    return parsed


def _optional_environment_value(name: str) -> str | None:
    value = os.getenv(name, "").strip()
    return value or None


def _validate_identifier(name: str, value: str | None) -> str | None:
    if value is not None and not _SAFE_IDENTIFIER.fullmatch(value):
        raise ValueError(
            f"{name} must start with a letter or underscore and contain only "
            "letters, numbers, and underscores."
        )
    return value


@dataclass(frozen=True)
class DatabricksSettings:
    host: str | None
    config_profile: str | None
    catalog: str | None
    schema: str | None
    volume: str | None
    bronze_table: str

    @property
    def target_is_configured(self) -> bool:
        return all((self.catalog, self.schema, self.volume))

    @property
    def authentication_is_configured(self) -> bool:
        return bool(self.config_profile or self.host)

    @property
    def volume_root(self) -> str:
        if not self.target_is_configured:
            raise ValueError(
                "Set DATABRICKS_CATALOG, DATABRICKS_SCHEMA, and "
                "DATABRICKS_VOLUME before using the configured Volume."
            )
        return f"/Volumes/{self.catalog}/{self.schema}/{self.volume}"

    @property
    def bronze_table_name(self) -> str:
        if not self.target_is_configured:
            raise ValueError(
                "Set DATABRICKS_CATALOG, DATABRICKS_SCHEMA, and "
                "DATABRICKS_VOLUME before using the Bronze table."
            )
        return f"{self.catalog}.{self.schema}.{self.bronze_table}"


@dataclass(frozen=True)
class Settings:
    app_name: str
    app_env: str
    log_level: str
    data_dir: Path
    reports_dir: Path
    max_csv_size_mb: int
    max_pdf_size_mb: int
    databricks: DatabricksSettings

    @classmethod
    def from_environment(cls) -> "Settings":
        load_dotenv(PROJECT_ROOT / ".env", override=False)

        log_level = os.getenv("LOG_LEVEL", "INFO").strip().upper()
        if log_level not in _SUPPORTED_LOG_LEVELS:
            supported = ", ".join(sorted(_SUPPORTED_LOG_LEVELS))
            raise ValueError(f"LOG_LEVEL must be one of: {supported}")

        databricks_host = _optional_environment_value("DATABRICKS_HOST")
        if databricks_host is not None:
            databricks_host = databricks_host.rstrip("/")
            parsed_host = urlparse(databricks_host)
            if (
                parsed_host.scheme != "https"
                or not parsed_host.netloc
                or parsed_host.path
                or parsed_host.query
                or parsed_host.fragment
            ):
                raise ValueError(
                    "DATABRICKS_HOST must be an HTTPS workspace URL without "
                    "a path, query, or fragment."
                )

        databricks = DatabricksSettings(
            host=databricks_host,
            config_profile=_optional_environment_value(
                "DATABRICKS_CONFIG_PROFILE"
            ),
            catalog=_validate_identifier(
                "DATABRICKS_CATALOG",
                _optional_environment_value("DATABRICKS_CATALOG"),
            ),
            schema=_validate_identifier(
                "DATABRICKS_SCHEMA",
                _optional_environment_value("DATABRICKS_SCHEMA"),
            ),
            volume=_validate_identifier(
                "DATABRICKS_VOLUME",
                _optional_environment_value("DATABRICKS_VOLUME"),
            ),
            bronze_table=_validate_identifier(
                "DATABRICKS_BRONZE_TABLE",
                _optional_environment_value("DATABRICKS_BRONZE_TABLE")
                or "bronze_loan_applications",
            )
            or "bronze_loan_applications",
        )

        return cls(
            app_name=os.getenv("APP_NAME", "Credence").strip() or "Credence",
            app_env=os.getenv("APP_ENV", "local").strip() or "local",
            log_level=log_level,
            data_dir=_configured_path(os.getenv("DATA_DIR", "data"), "data"),
            reports_dir=_configured_path(
                os.getenv("REPORTS_DIR", "reports"), "reports"
            ),
            max_csv_size_mb=_positive_int("MAX_CSV_SIZE_MB", 10),
            max_pdf_size_mb=_positive_int("MAX_PDF_SIZE_MB", 20),
            databricks=databricks,
        )
