# Cloud Data Quality & Observability Platform

A production-style portfolio application for retail data quality operations. Upload CSV/JSON order datasets, configure validation rules, execute asynchronous jobs, inspect quarantined records and monitor run-level quality metrics. The original retail ELT workflow (Pandas, PostgreSQL, Airflow, dbt, S3 staging) remains available.

## Architecture

```mermaid
flowchart LR
  U[React + TypeScript dashboard] --> A[FastAPI REST service]
  X[Airflow scheduled submission] --> A
  A --> P[(PostgreSQL metadata + quarantine)]
  A --> B[(Blob Storage / local files)]
  W[Python validation worker] --> P
  W --> B
  W --> V[Shared retail validation rules]
  A --> M[Application logs]
  W --> M
  subgraph Azure deployment target
    P
    B
    A
    W
    M
  end
```

- **API/UI:** tenant-scoped operator/viewer tokens, byte-limited CSV/JSON upload, dataset inventory, configurable quantity/discount thresholds, run history, alert thresholds and paginated quarantine.
- **Execution:** durable SQL-backed queue, PostgreSQL `FOR UPDATE SKIP LOCKED` claims, bounded exponential retries, expired-lease recovery and fencing; result and quarantine writes are transactional.
- **Storage:** immutable object keys, SHA-256 verification, local filesystem or Azure Blob Storage with managed identity.
- **Azure target:** Container Apps (API and worker), private-network PostgreSQL Flexible Server, private Blob container, ACR, Key Vault and Azure Monitor/Log Analytics. Terraform configuration is provided; cloud deployment is not claimed to be completed.
- **Original warehouse:** [existing batch pipeline, dbt and Airflow](docs/original-elt.md). The observatory shares its order-validation logic but maintains a separate metadata schema; it does not load observatory runs into the original fact table.

## Local quick start (Docker + PostgreSQL)

Requirements: Docker Desktop or Docker Engine with Compose.

```bash
export DQ_ADMIN_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose -f docker-compose.yml -f compose.platform.yml up --build -d
curl -f http://localhost:8000/health/ready

# Create a workspace once. Save the returned tokens privately.
curl -sS -X POST http://localhost:8000/api/v1/workspaces \
  -H "X-Admin-Key: $DQ_ADMIN_KEY" \
  -H "Content-Type: application/json" \
  -d '{"name":"Retail Operations"}'
```

Open **http://localhost:8000** and enter the operator token. A viewer token is read-only. Tokens are displayed only during workspace creation; the server stores hashes, never raw tokens. The browser holds the token in memory until disconnect or reload.

Generate synthetic data:

```bash
python -m pip install -r requirements-platform.txt
python -m src.generate_data --rows 10000 --out data/raw
```

Upload `data/raw/orders.csv` on Datasets, select it in Validation runs, and start a run. Set a stricter failure threshold to test alerts. The original file is immutable; to reprocess corrected data, upload a new file and run validation again.

## Local quick start (without Docker)

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-platform.txt pytest httpx boto3
(cd frontend && npm ci && npm run build)
export DQ_ADMIN_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
python -m uvicorn platform_service.asgi:app --host 127.0.0.1 --port 8000
```

In a second terminal in the repository root (activate the same venv):

```bash
python -m platform_service.worker
```

Both processes default to the same SQLite database and `data/platform` local object storage. Create a workspace as above. SQLite is intended for a local demo, not distributed deployment. See [API and operations](docs/operations.md) and [Azure deployment](docs/azure.md), including a one-shot, credit-protected deploy/test/teardown script.

## Verification

```bash
python -m pytest -q
(cd frontend && npm ci && npm run build)
python -m scripts.benchmark_platform --rows 200000 --requests 200 --concurrency 8
```

Local benchmark (synthetic orders, SQLite WAL, in-process ASGI, local files):

| Measure | Observed |
|---|---:|
| Input rows | 201,000 |
| Accepted unique records | 199,600 |
| Quarantined records | 402 |
| Duplicates removed | 998 |
| Upload + queue + validation + result persistence + status read | 1.832 s |
| End-to-end rows/sec | 109,703.74 |
| Concurrent metadata GET p95 (8 threads, 200 requests) | 43.848 ms |

[Raw benchmark output](docs/benchmark-local.json). Numbers measure one local execution, not Azure throughput, production traffic or external HTTP latency. CI is configured for Python tests on SQLite and PostgreSQL, frontend build, Terraform validation and container build.

## Project boundaries

This is a portfolio-grade application using synthetic retail data. Workspace keys are provisioned by an administrator; external identity/SSO, token rotation/revocation, abuse controls, quotas, production load testing, automated DB migrations, managed alert rules, HA and incident operations remain future work. The DB queue is used in place of Service Bus so the baseline footprint stays manageable. Azure cloud resources and provider execution have not yet been verified through a live deployment.
