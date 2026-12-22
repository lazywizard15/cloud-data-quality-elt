# API and operations

REST documentation: `/docs` and `/openapi.json`. All workspace endpoints require an Authorization bearer token. Only operators can upload and queue work. An administrator provisions a workspace with `X-Admin-Key`; the admin key alone does not access workspace data.

| Method | Endpoint | Access |
|---|---|---|
| POST | /api/v1/workspaces | Admin provisioning key |
| GET | /api/v1/me | Workspace |
| POST | /api/v1/datasets | Operator |
| GET | /api/v1/datasets | Workspace |
| POST | /api/v1/runs | Operator |
| GET | /api/v1/runs | Workspace |
| GET | /api/v1/runs/{id} | Workspace |
| GET | /api/v1/runs/{id}/quarantine | Workspace |
| GET | /health/live | Public |
| GET | /health/ready | Public |

## Schema and semantics

CSV or JSON object-array uploads require order_id, customer_id, product_id, quantity, discount_pct, status, channel, order_ts and updated_at. The cap is 25 MiB and 250,000 input records. Missing columns or unreadable files fail the job permanently. Invalid individual records are quarantined with all detected reasons. Accepted duplicate order IDs keep the latest valid updated_at. The invariant is total = accepted unique + quarantine + duplicates. Quality pass rate includes duplicate rows that passed validation; duplicates are reported separately. These are validation metrics, not sales/warehouse metrics.

The worker claims queued runs using a transaction. A lease expires after ten minutes; a replacement may claim an expired run. Completion requires ownership and an unexpired lease. Transient failures retry with short exponential delays for three total attempts; invalid datasets fail immediately. Failed runs and original dataset evidence are retained. The UI polls every two seconds.

## Scheduled ingestion

The optional `retail_quality_observatory` Airflow DAG submits a mounted orders CSV to the API. Mount the project at /opt/project in the Airflow runtime and install httpx. Provide DQ_API_URL and DQ_OPERATOR_TOKEN through runtime secret management. Run:
```bash
export DQ_API_URL=http://localhost:8000
# set DQ_OPERATOR_TOKEN privately
python -m scripts.submit_dataset data/raw/orders.csv
```
The DAG waits for completion; it does not automatically retry a submission to avoid unintentionally creating repeated runs. It is distinct from the original warehouse DAG.

## Operational checks

- Readiness verifies DB connectivity, liveness verifies the API process.
- Request and worker logs report status, elapsed time, request ID and job ID; no token or record content is logged by application code.
- Check stuck runs, worker logs and PostgreSQL connection counts before increasing replicas.
- Use the generated synthetic data only when running a public demo.
- Configure HTTPS and ingress request-size/rate limits before exposing uploads to untrusted users. The application rejects files over 25 MiB after multipart parsing, which is not an ingress-level denial-of-service control.
- Before a real production release, add token expiry/rotation/revocation, audit logging, per-workspace limits, a least-privilege DB account with explicit migrations, backup restore drills, and an outbox/reconciliation mechanism for object-write/DB-write failures.
