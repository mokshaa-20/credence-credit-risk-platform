# Credence

Credence is a learning project for exploring credit-risk data workflows. It is
intended to support human review, not to make automatic loan approval or
rejection decisions.

## Architecture

The local Streamlit app is the user interface. Databricks Free Edition is used
for lakehouse processing, model work, and job orchestration. The
architecture is deliberately introduced in small steps:

1. The app accepts CSV loan applications and PDF financial documents, validates
   them locally, and extracts selectable PDF text for review.
2. After an explicit user action, validated files are staged in a Unity Catalog
   Volume with a separate metadata manifest.
3. A Databricks notebook ingests staged CSV files into a Bronze Delta table.
   Silver (validated and cleaned data) and Gold (features and risk results)
   remain later phases.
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
│   ├── services/
│   │   ├── csv_validation.py
│   │   ├── databricks_client.py
│   │   ├── file_validation.py
│   │   ├── pdf_extraction.py
│   │   └── volume_storage.py
│   └── modeling/              # Model training, evaluation, and explanations
├── databricks/
│   ├── notebooks/
│   │   └── bronze_ingest.py   # Databricks-only Auto Loader notebook
│   └── job_config/            # Job configuration (later phases)
├── tests/
├── data/                      # Local development data; excluded from Git
└── reports/                   # Generated reports; excluded from Git
```

## Implementation phases

1. **Foundation:** project structure, settings, logging, and a minimal Streamlit
   app.
2. **Upload and validation:** CSV/PDF upload, schema-based CSV validation, file
   checks, and PDF text extraction for review.
3. **Databricks integration and Bronze (current):** profile-based
   authentication, explicit file staging, metadata manifests, and incremental
   Bronze Delta ingestion.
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
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m streamlit run app.py
```

The `.env` file is optional for local validation defaults, but can be edited to
change the app name, environment label, log level, upload limits, and
Databricks non-secret target/profile settings. It is ignored by Git. No
Databricks credentials are needed to validate files locally.

## Databricks Free Edition setup

The local app uses the Databricks SDK and its unified authentication. The
recommended beginner setup is a user OAuth profile created by the Databricks
CLI. The CLI profile stores authentication outside this repository; do not put
tokens in `.env`, source files, or Git.

1. Install the Databricks CLI from PowerShell:

   ```powershell
   winget install Databricks.DatabricksCLI
   ```

   Then verify it with `databricks -v`; use the
   [official Windows installation instructions](https://docs.databricks.com/aws/en/dev-tools/cli/install)
   if WinGet is unavailable.
2. Sign in to your workspace and create a local profile:

   ```powershell
   databricks auth login --host https://<your-workspace-host> --profile credence-dev
   databricks auth describe --profile credence-dev
   ```

3. In Databricks Catalog Explorer, choose an existing catalog, create a
   development schema if needed, and create a **managed Volume** in that schema.
   The signed-in identity needs `USE CATALOG`, `USE SCHEMA`, `READ VOLUME`, and
   `WRITE VOLUME` privileges. The notebook also needs `CREATE TABLE` on the
   schema when its Bronze table does not exist yet, and `MODIFY` on it for
   subsequent writes. Object creation also requires the appropriate `CREATE
   SCHEMA` / `CREATE VOLUME` privileges; the app does not create Unity Catalog
   objects.
4. Copy `.env.example` to `.env` if you have not already, then set the
   non-secret target/profile values:

   ```text
   DATABRICKS_CONFIG_PROFILE=credence-dev
   DATABRICKS_CATALOG=<your-catalog>
   DATABRICKS_SCHEMA=<your-development-schema>
   DATABRICKS_VOLUME=<your-volume>
   DATABRICKS_BRONZE_TABLE=bronze_loan_applications
   ```

   `DATABRICKS_HOST` can be set to your workspace HTTPS URL if your chosen
   authentication configuration requires it. Alternatively, configure the
   supported SDK environment authentication outside the repository. The app
   validates workspace URLs and Unity Catalog identifiers.
5. Launch Streamlit using the local setup command above. Expand **Databricks
   connection and staging setup**, then select **Test Databricks connection**.
   This checks the signed-in user and configured catalog, schema, and Volume.
   A successful read check does not guarantee write access; the actual upload
   checks `WRITE VOLUME`.
6. Upload a valid CSV or PDF and choose its explicit staging button. Files are
   uploaded from memory to `uploads/csv/` or `uploads/pdf/`; an individual JSON
   manifest is written under `metadata/uploads/`. The remote filename is
   sanitized and prefixed with a unique ID, and uploads use overwrite-disabled
   writes. The original filename, byte size, MIME type, SHA-256 digest, upload
   ID, and UTC timestamp are stored in the manifest. File contents and original
   names are not written to application logs.
7. To run the Bronze notebook, import
   `databricks/notebooks/bronze_ingest.py` into the Databricks workspace as a
   Python notebook, select serverless notebook compute, and provide the same
   catalog/schema/Volume plus the Bronze table widget values. Run the notebook.
   It reads only `uploads/csv/`, writes
   `<catalog>.<schema>.bronze_loan_applications` as Delta, and stores Auto
   Loader schema/checkpoint state in `metadata/bronze/`. Keep that checkpoint
   path between runs; it is what lets Auto Loader skip files it has already
   processed. When a newly uploaded CSV adds columns, Auto Loader can update
   its stored schema; if a run stops for schema evolution, rerun the notebook
   with the same checkpoint.

Free Edition provides serverless compute only and applies usage quotas. This
project does not need local PySpark. The Bronze notebook must run in Databricks;
the local unit tests mock SDK calls and do not verify an actual workspace
connection or notebook run.

## Current status

Phase 3 retains the Phase 2 CSV and PDF validation workflows and adds optional
Unity Catalog staging and a Databricks-only Bronze notebook. Without
Databricks configuration, users can still validate/preview files locally. The
CSV schema in
`schemas/loan_application.schema.json` requires `applicant_id`, `annual_income`,
`loan_amount`, and `loan_term_months`; update this file to match the dataset you
intend to use. CSV values are displayed as text for preview, not cleaned or
transformed. PDF text is extracted locally with PyMuPDF; scanned PDFs may have
no selectable text because OCR is not included. Files are uploaded to the
configured Volume only when the user explicitly stages them. Silver/Gold ETL,
model training, predictions, and reports are not implemented.

Maximum upload sizes can be changed with `MAX_CSV_SIZE_MB` and
`MAX_PDF_SIZE_MB` in the local `.env` file. Both values must be positive whole
numbers.

## Run tests

Install the optional test dependency and run the synthetic-file tests:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest
```
