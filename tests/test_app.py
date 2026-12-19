from pathlib import Path

from streamlit.testing.v1 import AppTest


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_app_renders_csv_and_pdf_upload_workflows():
    app = AppTest.from_file(str(PROJECT_ROOT / "app.py")).run()

    assert not app.exception
    assert app.title[0].value == "Credence"
    assert any("Loan application CSV" in tab.label for tab in app.tabs)
    assert any("Financial document PDFs" in tab.label for tab in app.tabs)
