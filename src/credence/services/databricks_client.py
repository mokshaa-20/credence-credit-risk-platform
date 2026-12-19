from dataclasses import dataclass
from typing import Any

import requests
from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import (
    DatabricksError,
    NotFound,
    PermissionDenied,
    Unauthenticated,
)

from credence.config import DatabricksSettings


class DatabricksConnectionError(RuntimeError):
    """Raised when Databricks authentication or resource checks fail."""


@dataclass(frozen=True)
class DatabricksConnectionStatus:
    user_name: str
    volume_path: str


class DatabricksClient:
    def __init__(
        self,
        settings: DatabricksSettings,
        workspace: Any | None = None,
    ) -> None:
        self._settings = settings
        if workspace is not None:
            self._workspace = workspace
            return

        if not settings.authentication_is_configured:
            raise DatabricksConnectionError(
                "Databricks authentication is not configured. Set "
                "DATABRICKS_CONFIG_PROFILE or configure supported Databricks "
                "environment authentication in your local environment."
            )

        try:
            self._workspace = WorkspaceClient(
                host=settings.host,
                profile=settings.config_profile,
            )
        except (DatabricksError, OSError, ValueError) as exc:
            raise DatabricksConnectionError(
                "Could not initialize Databricks authentication. Check that "
                "the configured CLI profile exists or that environment-based "
                "authentication is complete."
            ) from exc

    def test_connection(self) -> DatabricksConnectionStatus:
        if not self._settings.target_is_configured:
            missing = [
                setting
                for setting, value in (
                    ("DATABRICKS_CATALOG", self._settings.catalog),
                    ("DATABRICKS_SCHEMA", self._settings.schema),
                    ("DATABRICKS_VOLUME", self._settings.volume),
                )
                if not value
            ]
            raise DatabricksConnectionError(
                "Set the following Unity Catalog settings: "
                + ", ".join(missing)
                + "."
            )

        try:
            current_user = self._workspace.current_user.me()
            self._workspace.catalogs.get(name=self._settings.catalog)
            self._workspace.schemas.get(
                full_name=f"{self._settings.catalog}.{self._settings.schema}"
            )
            self._workspace.volumes.read(
                name=(
                    f"{self._settings.catalog}.{self._settings.schema}."
                    f"{self._settings.volume}"
                )
            )
            volume_path = self._settings.volume_root
            self._workspace.files.get_directory_metadata(
                directory_path=volume_path
            )
        except Unauthenticated as exc:
            raise DatabricksConnectionError(
                "Databricks authentication failed. Run `databricks auth login` "
                "for the configured profile, or check your environment-based "
                "authentication."
            ) from exc
        except PermissionDenied as exc:
            raise DatabricksConnectionError(
                "Databricks denied access. Check USE CATALOG, USE SCHEMA, and "
                "READ VOLUME permissions. Uploading also requires WRITE VOLUME."
            ) from exc
        except NotFound as exc:
            raise DatabricksConnectionError(
                "The configured catalog, schema, volume, or Volume path was "
                "not found. Check the Unity Catalog settings and create the "
                "target objects first."
            ) from exc
        except (DatabricksError, requests.ConnectionError, requests.Timeout) as exc:
            raise DatabricksConnectionError(
                "The Databricks connection check failed. Verify the workspace "
                "URL, authentication profile, network access, and configured "
                "Unity Catalog target."
            ) from exc

        user_name = (
            getattr(current_user, "user_name", None)
            or getattr(current_user, "display_name", None)
            or "authenticated user"
        )
        return DatabricksConnectionStatus(
            user_name=user_name,
            volume_path=volume_path,
        )

    @property
    def workspace(self) -> Any:
        return self._workspace
