import io
import json
from pathlib import Path
from types import SimpleNamespace

from streamlit.testing.v1 import AppTest

import credence.services.databricks_client as databricks_client

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_app_renders_csv_and_pdf_upload_workflows():
    app = AppTest.from_file(str(PROJECT_ROOT / "app.py")).run()

    assert not app.exception
    assert app.title[0].value == "Credence"
    assert any("Loan application CSV" in tab.label for tab in app.tabs)
    assert any("Financial document PDFs" in tab.label for tab in app.tabs)


def test_duplicate_csv_requires_confirmation_before_reupload(monkeypatch):
    class FakeFiles:
        def __init__(self):
            self.uploaded: dict[str, bytes] = {}

        def list_directory_contents(self, *, directory_path):
            return [
                SimpleNamespace(is_directory=False, path=path)
                for path in self.uploaded
                if path.endswith(".json")
            ]

        def download(self, *, file_path):
            return SimpleNamespace(contents=io.BytesIO(self.uploaded[file_path]))

        def create_directory(self, *, directory_path):
            return None

        def upload(self, *, file_path, contents, overwrite):
            assert overwrite is False
            self.uploaded[file_path] = contents.read()

    fake_files = FakeFiles()

    class FakeDatabricksClient:
        def __init__(self, _settings):
            self.workspace = SimpleNamespace(files=fake_files)

        def test_connection(self):
            return None

    monkeypatch.setattr(
        databricks_client, "DatabricksClient", FakeDatabricksClient
    )
    monkeypatch.setenv("DATABRICKS_CONFIG_PROFILE", "credence-app-test")
    monkeypatch.setenv("DATABRICKS_CATALOG", "main")
    monkeypatch.setenv("DATABRICKS_SCHEMA", "credence_test")
    monkeypatch.setenv("DATABRICKS_VOLUME", "uploads")

    content = (
        b"applicant_id,annual_income,loan_amount,loan_term_months\n"
        b"applicant-1,50000,10000,36\n"
    )
    app = AppTest.from_file(str(PROJECT_ROOT / "app.py")).run(timeout=20)
    app.file_uploader[0].set_value(
        ("applications.csv", content, "text/csv")
    ).run(timeout=20)

    stage_button = next(
        button
        for button in app.button
        if button.label == "Stage validated CSV to Databricks"
    )
    stage_button.click().run(timeout=20)
    first_upload_paths = set(fake_files.uploaded)
    assert len(first_upload_paths) == 2

    stage_button = next(
        button
        for button in app.button
        if button.label == "Stage validated CSV to Databricks"
    )
    stage_button.click().run(timeout=20)
    assert any(
        "identical file has already been staged" in item.value
        for item in app.warning
    )
    assert set(fake_files.uploaded) == first_upload_paths
    assert any(
        button.label == "Confirm intentional re-upload" for button in app.button
    )

    confirm_button = next(
        button
        for button in app.button
        if button.label == "Confirm intentional re-upload"
    )
    confirm_button.click().run(timeout=20)

    assert len(fake_files.uploaded) == 4
    assert first_upload_paths < set(fake_files.uploaded)
    manifests = [
        json.loads(content)
        for path, content in fake_files.uploaded.items()
        if path.endswith(".json")
    ]
    assert len({manifest["upload_id"] for manifest in manifests}) == 2
    assert len({manifest["staged_path"] for manifest in manifests}) == 2
    assert any("File staged successfully" in item.value for item in app.success)
