#!/usr/bin/env bash
# This script is deliberately restricted to a credit-covered disposable demo.
set -Eeuo pipefail
umask 077

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
for command in az terraform git python3 npm npx; do
  command -v "$command" >/dev/null || { echo "Missing prerequisite: $command" >&2; exit 2; }
done

# Require an active user-selected Azure CLI subscription. Never upgrade it.
subscription="$(az account show --query id -o tsv)"
[ -n "$subscription" ] || { echo "Run az login and select your own subscription." >&2; exit 2; }
state="$(az account show --query state -o tsv)"
[ "$state" = "Enabled" ] || { echo "Subscription is not Enabled." >&2; exit 2; }
limit="$(az rest --method get --url "https://management.azure.com/subscriptions/$subscription?api-version=2022-12-01" --query subscriptionPolicies.spendingLimit -o tsv)"
if [ "$limit" != "On" ]; then
  echo "STOP: Azure spending limit is not On (returned: ${limit:-unknown}). No resources were created." >&2
  echo "Use a credit-bearing free/education subscription with its spending limit enabled." >&2
  exit 3
fi
export ARM_SUBSCRIPTION_ID="$subscription"
export TF_IN_AUTOMATION=1
export ARM_USE_CLI=true
region="${DQ_AZURE_REGION:-eastus}"
prefix="$(python3 -c 'import secrets; print("dq"+secrets.token_hex(5))')"
group="$prefix-dq-rg"
# Fresh random group; never delete a resource group that already exists.
exists="$(az group exists --name "$group" --subscription "$subscription" -o tsv)"
[ "$exists" = "false" ] || { echo "Resource group collision or unknown state; stopping." >&2; exit 2; }
export TF_VAR_prefix="$prefix"
export TF_VAR_location="$region"
export TF_VAR_postgres_password="$(python3 -c 'import secrets; print("Aa1!"+secrets.token_hex(24))')"
export TF_VAR_admin_key="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
export DQ_ADMIN_KEY="$TF_VAR_admin_key"

# Pin the image to the current committed tree. Do not upload local untracked
# files, Azure CLI credentials, dotenv files, node_modules or Terraform state.
git diff --quiet HEAD -- Dockerfile .dockerignore requirements-platform.txt frontend src platform_service infra scripts || {
  echo "Commit or stash changes to deployment files before running this demo." >&2; exit 2;
}
commit="$(git rev-parse HEAD)"
tag="$(git rev-parse --short HEAD)"
export DQ_COMMIT="$commit"
tmp="$(mktemp -d "${TMPDIR:-/tmp}/dq-azure-demo.XXXXXXXX")"
attempted=0
cleanup() {
  rc=$?
  trap - EXIT INT TERM
  set +e
  if [ "$attempted" = "1" ]; then
    echo "Removing only the disposable resource group: $group"
    exists="$(az group exists --name "$group" --subscription "$subscription" -o tsv)"
    exists_rc=$?
    if [ "$exists_rc" -ne 0 ]; then
      echo "Could not verify resource group state. Inspect Azure portal immediately: $group" >&2
      echo "Private Terraform files retained temporarily at $tmp" >&2
      exit 4
    fi
    if [ "$exists" = "true" ]; then
      owner_tag="$(az group show --name "$group" --subscription "$subscription" --query tags.project -o tsv)"
      if [ "$owner_tag" != "data-quality-observatory" ]; then
        echo "Group ownership tag missing; not deleting automatically. Inspect $group now." >&2
        echo "Private Terraform files retained at $tmp" >&2
        exit 4
      fi
      if ! az group delete --name "$group" --subscription "$subscription" --yes --no-wait ||
         ! az group wait --deleted --name "$group" --subscription "$subscription" --interval 15 --timeout 1200 ||
         [ "$(az group exists --name "$group" --subscription "$subscription" -o tsv)" != "false" ]; then
        echo "CLEANUP NOT VERIFIED. Delete $group in Azure portal; check billing." >&2
        echo "Private Terraform files retained at $tmp" >&2
        exit 4
      fi
    elif [ "$exists" != "false" ]; then
      echo "Unknown cleanup state. Inspect $group in Azure portal." >&2
      echo "Private Terraform files retained at $tmp" >&2
      exit 4
    fi
    echo "Confirmed resource group removed."
  fi
  rm -rf -- "$tmp"
  unset TF_VAR_postgres_password TF_VAR_admin_key DQ_ADMIN_KEY
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

echo "Subscription: $(az account show --query name -o tsv)"
echo "Region: $region | New disposable group: $group"
echo "Credit protection: spending limit On. Azure credits may be consumed."
echo "No marketplace purchases or subscription upgrades. Resources will be removed after verification."
echo "Credits must be active. A spending limit is not a guarantee against every type of charge."
read -r -p "Confirm personal credit-backed subscription and teardown (type DEMO): " approval
[ "$approval" = "DEMO" ] || { echo "Cancelled; nothing provisioned."; exit 0; }

# Prepare the browser and Terraform before starting billable resources.
mkdir -p "$tmp/build" "$tmp/browser" "$tmp/infra" "$root/data"
git archive "$commit" Dockerfile .dockerignore requirements-platform.txt frontend src platform_service | tar -x -C "$tmp/build"
git archive "$commit" infra/main.tf | tar -x -C "$tmp"
git archive "$commit" frontend | tar -x -C "$tmp/browser"
(cd "$tmp/browser/frontend" && npm ci --no-audit --no-fund && npx playwright install chromium)
terraform -chdir="$tmp/infra" init -input=false
terraform -chdir="$tmp/infra" validate
terraform -chdir="$tmp/infra" plan -input=false -var="image_tag=" -out=foundation.tfplan

# Recheck the spending limit and current subscription just before apply.
[ "$(az account show --query id -o tsv)" = "$subscription" ] || { echo "Subscription changed; stopping." >&2; exit 2; }
[ "$(az rest --method get --url "https://management.azure.com/subscriptions/$subscription?api-version=2022-12-01" --query subscriptionPolicies.spendingLimit -o tsv)" = "On" ] || { echo "Spending protection changed; stopping." >&2; exit 3; }
attempted=1
terraform -chdir="$tmp/infra" apply -input=false foundation.tfplan
registry="$(terraform -chdir="$tmp/infra" output -raw registry_name)"
# Avoid leaking anything from the local working directory into cloud build context.
[ "$(az rest --method get --url "https://management.azure.com/subscriptions/$subscription?api-version=2022-12-01" --query subscriptionPolicies.spendingLimit -o tsv)" = "On" ] || { echo "Spending protection changed; stopping." >&2; exit 3; }
az acr build --subscription "$subscription" --registry "$registry" --image "dq-platform:$tag" "$tmp/build"

terraform -chdir="$tmp/infra" plan -input=false -var="image_tag=$tag" -out=app.tfplan
[ "$(az rest --method get --url "https://management.azure.com/subscriptions/$subscription?api-version=2022-12-01" --query subscriptionPolicies.spendingLimit -o tsv)" = "On" ] || { echo "Spending protection changed; stopping." >&2; exit 3; }
terraform -chdir="$tmp/infra" apply -input=false app.tfplan
export DQ_E2E_URL="$(terraform -chdir="$tmp/infra" output -raw api_url)"
case "$DQ_E2E_URL" in https://*) ;; *) echo "Missing HTTPS endpoint" >&2; exit 1;; esac

# Bounded readiness wait; no indefinite billed resources.
python3 - <<'PY'
import os,time,urllib.request
url=os.environ["DQ_E2E_URL"] + "/health/ready"
deadline=time.monotonic()+600
while time.monotonic()<deadline:
    try:
        with urllib.request.urlopen(url,timeout=10) as r:
            if r.status==200:
                print("Azure API is ready.")
                break
    except Exception:
        time.sleep(10)
else:
    raise SystemExit("Azure API readiness timed out")
PY
export DQ_EVIDENCE_PATH="$root/data/azure-demo-$prefix.json"
(cd "$tmp/browser/frontend" && npm run test:e2e)
echo "Azure verification receipt: $DQ_EVIDENCE_PATH"
echo "Checks passed; automatic teardown begins now."
# EXIT trap removes group and verifies deletion even on most failures.
