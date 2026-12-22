# Azure deployment guide (not executed in this repository's local validation)

## Cost and prerequisites

**Provisioning creates billable resources.** PostgreSQL, ACR, storage, Log Analytics and one always-on worker/API replica are not guaranteed to be free. Review the Azure pricing calculator for your region and subscription, set a budget, and destroy the demo resources when finished. Do not try this on an employer's subscription. Terraform >=1.6, Azure CLI, access to register providers and create resources/role assignments are required. A first apply can encounter Azure RBAC propagation delays; wait for propagation and rerun after inspecting the error.

## Deploy

1. Authenticate and select your own subscription with `az login` and `az account set --subscription <subscription-id>`. Export ARM_SUBSCRIPTION_ID.
2. From repo root, copy `infra/terraform.tfvars.example` to `infra/terraform.tfvars`. Replace prefix with a unique lowercase prefix. Do not commit tfvars or secrets. Use a password meeting Azure requirements and an independent random admin key (at least 32 chars).
3. Export TF_VAR_postgres_password and TF_VAR_admin_key via your secure local shell. Avoid writing secrets to shell history. **Terraform state contains credentials**, despite sensitive variable markings; use encrypted and access-controlled remote state before shared use.

```bash
terraform -chdir=infra init
terraform -chdir=infra validate
terraform -chdir=infra plan -out=tfplan
# Only after reviewing the plan and checking cost:
terraform -chdir=infra apply tfplan
REGISTRY=$(terraform -chdir=infra output -raw registry_name)
TAG=$(git rev-parse --short HEAD)
az acr build --registry "$REGISTRY" --image "dq-platform:$TAG" .
terraform -chdir=infra plan -var="image_tag=$TAG" -out=tfplan
terraform -chdir=infra apply tfplan
terraform -chdir=infra output -raw api_url
```

Use the HTTPS endpoint to create a workspace (see README). Upload synthetic orders, verify readiness, wait for a successful run and examine quarantine. Inspect Container Apps revision health, database connection metrics and the Log Analytics workspace for console logs. Example KQL (table availability depends on environment):

```kusto
ContainerAppConsoleLogs_CL
| where TimeGenerated > ago(1h)
| where Log_s has "run=" or Log_s has "request="
| project TimeGenerated, ContainerAppName_s, Log_s
| order by TimeGenerated desc
```

The app and worker use a user-assigned managed identity to access the private Blob container and pull the registry image. Database URL and admin key are secret references to Key Vault. PostgreSQL has no public network access and connects using TLS verification. The app's HTTPS ingress is public; restrict access or add a gateway for non-demo use. The storage account endpoint and Key Vault endpoint remain public with auth enforced; private endpoints, database app-specific users, separate identities and token lifecycle management are hardening tasks. The initial schema is created by the app with a PostgreSQL advisory lock.

The React bundle is served from the same Container App origin as FastAPI to avoid unnecessary separate hosting/CORS configuration. Airflow/dbt run separately and are not provisioned by this Terraform. The PostgreSQL queue deliberately avoids provisioning Service Bus for the initial demo.

## Cleanup

After testing, export the same variables and use the image tag as deployed:
```bash
terraform -chdir=infra plan -destroy -var="image_tag=$TAG" -out=tfplan
terraform -chdir=infra apply tfplan
```
Verify the resource group is gone and check billing. Key Vault soft-deletion may retain the name for its retention period. Deleting resources also deletes demo data. Back up anything needed first.
