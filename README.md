# Credence

Credence is a learning project for exploring credit-risk data workflows. It is
intended to support human review, not to make automatic loan approval or
rejection decisions.

## Architecture

The local Streamlit app is the user interface. Databricks Free Edition is
planned for lakehouse processing, model work, and job orchestration. The
architecture is deliberately introduced in small steps:

1. The app will accept CSV loan applications and PDF financial documents.
2. Uploaded files will be staged in a Unity Catalog Volume. PDF text extraction
   will be handled in a later phase.
3. Databricks processing will organize data into Bronze (landed data), Silver
   (validated and cleaned data), and Gold (features and risk results) Delta
   tables.
4. A Lakeflow Job will run the processing workflow and provide execution status.
5. A scikit-learn baseline model will be evaluated and tracked with MLflow.
   Later, SHAP explanations and an applicant report will be added.
6. Model evaluation will use real held-out data and report appropriate metrics.
   Fairness assessment will compare model outcomes across relevant groups when
   suitable data is available. These results are decision-support information,
   not a substitute for human review or legal review.

Databricks Free Edition uses serverless compute and applies usage limits. The
project will avoid relying on custom compute and will use supported Unity
Catalog storage and job features. See the [Free Edition limitations](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations),
[Auto Loader documentation](https://docs.databricks.com/aws/en/ingestion/cloud-object-storage/auto-loader/),
and [Lakeflow Jobs documentation](https://docs.databricks.com/aws/en/jobs/).

## Planned project layout

```text
credence/
├── app.py
├── databricks.yml
├── requirements.txt
├── pyproject.toml
├── schemas/                  # Input schemas and validation rules
├── src/credence/
│   ├── config.py
│   ├── logging_config.py
│   ├── services/              # Application service modules
│   └── modeling/              # Model training, evaluation, and explanations
├── databricks/
│   ├── notebooks/             # Lakehouse processing code (later phases)
│   └── job_config/            # Job configuration (later phases)
├── tests/
├── data/                      # Local development data; excluded from Git
└── reports/                   # Generated reports; excluded from Git
```

## Implementation phases

1. **Foundation:** project structure, settings, logging, and a minimal Streamlit
   app.
2. **Upload and validation (current):** CSV/PDF upload, schema-based CSV
   validation, file checks, and PDF text extraction for review.
3. **Databricks ingestion:** secure connection setup, landing storage, and
   Bronze Delta data.
4. **Lakehouse transformations:** Silver and Gold data layers and job status.
5. **Modeling:** baseline training, model evaluation, fairness assessment,
   MLflow tracking, and SHAP explanations.
6. **Reports and verification:** downloadable applicant reports, tests, and
   setup documentation.

## Local setup (Windows PowerShell)

Use Python 3.10 or newer. From the project root:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m streamlit run app.py
```

The `.env` file is optional for the defaults, but can be edited to change the
app name, environment label, log level, or local data/report directories. It is
ignored by Git. No Databricks credentials are needed to run the Phase 1 app.

## Current status

Phase 2 provides in-memory CSV and PDF upload workflows. The CSV schema in
`schemas/loan_application.schema.json` requires `applicant_id`, `annual_income`,
`loan_amount`, and `loan_term_months`; update this file to match the dataset you
intend to use. CSV values are displayed as text for preview, not cleaned or
transformed. PDF text is extracted locally with PyMuPDF; scanned PDFs may have
no selectable text because OCR is not included. Uploads are not written to disk.
Databricks, ETL, model training, predictions, and reports are not implemented.

Maximum upload sizes can be changed with `MAX_CSV_SIZE_MB` and
`MAX_PDF_SIZE_MB` in the local `.env` file. Both values must be positive whole
numbers.

## Run tests

Install the optional test dependency and run the synthetic-file tests:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest
```
