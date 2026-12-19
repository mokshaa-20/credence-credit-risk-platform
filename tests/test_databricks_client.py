from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests
from databricks.sdk.errors import Unauthenticated

from credence.config import DatabricksSettings, Settings
from credence.services.databricks_client import (
    DatabricksClient,
    DatabricksConnectionError,
)


def configured_target() -> DatabricksSettings:
    return DatabricksSettings(
        host="https://workspace.example.com",
        config_profile="credence-test",
        catalog="main",
        schema="credence_dev",
        volume="uploads",
        bronze_table="bronze_loan_applications",
    )


def make_workspace():
    return SimpleNamespace(
        current_user=SimpleNamespace(
            me=Mock(return_value=SimpleNamespace(user_name="student@example.com"))
        ),
        catalogs=SimpleNamespace(get=Mock()),
        schemas=SimpleNamespace(get=Mock()),
        volumes=SimpleNamespace(read=Mock()),
        files=SimpleNamespace(
            get_directory_metadata=Mock()
        ),
    )


def clear_databricks_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "DATABRICKS_HOST",
        "DATABRICKS_CONFIG_PROFILE",
        "DATABRICKS_CATALOG",
        "DATABRICKS_SCHEMA",
        "DATABRICKS_VOLUME",
        "DATABRICKS_BRONZE_TABLE",
    ):
        monkeypatch.delenv(key, raising=False)


def test_settings_load_non_secret_databricks_target_from_environment(
    monkeypatch: pytest.MonkeyPatch,
):
    clear_databricks_environment(monkeypatch)
    monkeypatch.setenv("DATABRICKS_HOST", "https://workspace.example.com/")
    monkeypatch.setenv("DATABRICKS_CATALOG", "main")
    monkeypatch.setenv("DATABRICKS_SCHEMA", "credence_dev")
    monkeypatch.setenv("DATABRICKS_VOLUME", "uploads")

    settings = Settings.from_environment()

    assert settings.databricks.target_is_configured
    assert settings.databricks.authentication_is_configured
    assert settings.databricks.host == "https://workspace.example.com"
    assert settings.databricks.volume_root == "/Volumes/main/credence_dev/uploads"
    assert (
        settings.databricks.bronze_table_name
        == "main.credence_dev.bronze_loan_applications"
    )


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("DATABRICKS_HOST", "http://workspace.example.com"),
        ("DATABRICKS_HOST", "https://workspace.example.com/path"),
        ("DATABRICKS_CATALOG", "../other"),
        ("DATABRICKS_SCHEMA", "bad.schema"),
        ("DATABRICKS_VOLUME", "volume/name"),
    ],
)
def test_settings_reject_unsafe_databricks_configuration(
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    value: str,
):
    clear_databricks_environment(monkeypatch)
    monkeypatch.setenv(name, value)

    with pytest.raises(ValueError):
        Settings.from_environment()


def test_client_requires_authentication_configuration():
    target = configured_target()
    target_without_auth = DatabricksSettings(
        host=None,
        config_profile=None,
        catalog=target.catalog,
        schema=target.schema,
        volume=target.volume,
        bronze_table=target.bronze_table,
    )

    with pytest.raises(DatabricksConnectionError, match="authentication"):
        DatabricksClient(target_without_auth)


def test_client_reports_a_missing_cli_profile(monkeypatch: pytest.MonkeyPatch):
    target = DatabricksSettings(
        host=None,
        config_profile="credence-profile-that-does-not-exist",
        catalog="main",
        schema="credence_dev",
        volume="uploads",
        bronze_table="bronze_loan_applications",
    )

    def missing_profile(**_):
        raise ValueError("profile not found")

    monkeypatch.setattr(
        "credence.services.databricks_client.WorkspaceClient",
        missing_profile,
    )

    with pytest.raises(DatabricksConnectionError, match="CLI profile exists"):
        DatabricksClient(target)


def test_connection_check_resolves_identity_and_volume_access():
    workspace = make_workspace()
    client = DatabricksClient(configured_target(), workspace=workspace)

    status = client.test_connection()

    assert status.user_name == "student@example.com"
    assert status.volume_path == "/Volumes/main/credence_dev/uploads"
    workspace.catalogs.get.assert_called_once_with(name="main")
    workspace.schemas.get.assert_called_once_with(
        full_name="main.credence_dev"
    )
    workspace.volumes.read.assert_called_once_with(
        name="main.credence_dev.uploads"
    )
    workspace.files.get_directory_metadata.assert_called_once_with(
        directory_path="/Volumes/main/credence_dev/uploads"
    )


def test_connection_check_reports_missing_volume_settings():
    target = DatabricksSettings(
        host="https://workspace.example.com",
        config_profile="credence-test",
        catalog="main",
        schema=None,
        volume="uploads",
        bronze_table="bronze_loan_applications",
    )
    client = DatabricksClient(target, workspace=make_workspace())

    with pytest.raises(DatabricksConnectionError, match="DATABRICKS_SCHEMA"):
        client.test_connection()


def test_connection_check_reports_authentication_failure():
    workspace = make_workspace()
    workspace.current_user.me = lambda: (_ for _ in ()).throw(
        Unauthenticated("not authenticated")
    )
    client = DatabricksClient(configured_target(), workspace=workspace)

    with pytest.raises(DatabricksConnectionError, match="authentication failed"):
        client.test_connection()


def test_connection_check_reports_network_failure():
    workspace = make_workspace()
    workspace.current_user.me = lambda: (_ for _ in ()).throw(
        requests.ConnectionError("offline")
    )
    client = DatabricksClient(configured_target(), workspace=workspace)

    with pytest.raises(DatabricksConnectionError, match="connection check failed"):
        client.test_connection()


def test_local_settings_constructor_retains_phase_two_limits():
    settings = Settings(
        app_name="Credence",
        app_env="test",
        log_level="INFO",
        data_dir=Path("data"),
        reports_dir=Path("reports"),
        max_csv_size_mb=3,
        max_pdf_size_mb=4,
        databricks=configured_target(),
    )

    assert settings.max_csv_size_mb == 3
    assert settings.max_pdf_size_mb == 4
