# Cloud Data Quality & ELT Platform

A production-style data engineering project for retail analytics. The pipeline ingests multi-source operational data, validates and quarantines malformed records, performs idempotent de-duplication and incremental loading, creates analytics-ready fact/dimension tables, and adds dbt models/tests for downstream reporting.

## Architecture

`CSV/API source -> Python/Pandas validation -> quarantine + watermark -> PostgreSQL warehouse -> dbt staging/marts -> analytics`

Airflow orchestrates the pipeline with retries and scheduled runs. Docker Compose provides PostgreSQL locally. CI runs the Python data-quality tests.

## Key engineering features

- Incremental processing using an `updated_at` watermark.
- Idempotent de-duplication by business key and newest record version.
- Row-level quarantine with explicit error reasons.
- Star-schema style dimensions and order fact table.
- Data-quality gates for uniqueness, foreign-key completeness, and revenue validity.
- Airflow DAG with retries and serialized active runs.
- dbt staging + daily sales mart with schema tests.
- Dockerized PostgreSQL and GitHub Actions test workflow.

## Local runnable demo

```bash
python -m src.generate_data --rows 250000
python -m src.pipeline
pytest -q
```

The default demo uses SQLite so the core pipeline runs without external services. Set `DATABASE_URL` to a PostgreSQL SQLAlchemy URL to use the Docker/Postgres warehouse.
