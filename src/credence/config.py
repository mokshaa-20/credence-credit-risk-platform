import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[2]
_SUPPORTED_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}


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


@dataclass(frozen=True)
class Settings:
    app_name: str
    app_env: str
    log_level: str
    data_dir: Path
    reports_dir: Path
    max_csv_size_mb: int
    max_pdf_size_mb: int

    @classmethod
    def from_environment(cls) -> "Settings":
        load_dotenv(PROJECT_ROOT / ".env", override=False)

        log_level = os.getenv("LOG_LEVEL", "INFO").strip().upper()
        if log_level not in _SUPPORTED_LOG_LEVELS:
            supported = ", ".join(sorted(_SUPPORTED_LOG_LEVELS))
            raise ValueError(f"LOG_LEVEL must be one of: {supported}")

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
        )
