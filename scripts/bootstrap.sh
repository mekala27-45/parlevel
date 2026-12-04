#!/usr/bin/env bash
# One time setup for Parlevel. Run in Cloud Shell as the project owner:
#
#   bash scripts/bootstrap.sh PROJECT_ID [BILLING_ACCOUNT_ID]
#
# It creates the project if it does not exist, links billing, enables the services,
# creates one service account per component, creates a workload identity pool whose
# provider accepts only github.com/mekala27-45/parlevel, creates the state bucket and the
# container registry, makes sure a 30 dollar budget with alerts covers the project, and
# writes infra/project.env. None of the values it prints is a secret.
set -euo pipefail

PROJECT_ID="${1:?usage: bootstrap.sh PROJECT_ID [BILLING_ACCOUNT_ID]}"
BILLING_ACCOUNT="${2:-}"
REPO="mekala27-45/parlevel"
REGION="us-central1"
POOL="github"
PROVIDER="parlevel-repo"
BUDGET_USD=30
LABELS="app=parlevel"

log() { printf '\n== %s\n' "$*"; }

log "project ${PROJECT_ID}"
if ! gcloud projects describe "${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud projects create "${PROJECT_ID}" --name=parlevel --labels="${LABELS}"
fi
gcloud config set project "${PROJECT_ID}" >/dev/null
PROJECT_NUMBER="$(gcloud projects describe "${PROJECT_ID}" --format='value(projectNumber)')"

if [ -z "${BILLING_ACCOUNT}" ]; then
  BILLING_ACCOUNT="$(gcloud billing accounts list --filter=open=true --format='value(name)' --limit=1 | sed 's#billingAccounts/##')"
fi
if [ -z "${BILLING_ACCOUNT}" ]; then
  echo "No open billing account. Start the free trial in the console first." >&2
  exit 1
fi
linked="$(gcloud billing projects describe "${PROJECT_ID}" --format='value(billingAccountName)' || true)"
if [ "${linked}" != "billingAccounts/${BILLING_ACCOUNT}" ]; then
  gcloud billing projects link "${PROJECT_ID}" --billing-account="${BILLING_ACCOUNT}"
fi

log "services"
# The API takes at most 20 services per call.
gcloud services enable \
  iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com \
  cloudresourcemanager.googleapis.com serviceusage.googleapis.com \
  billingbudgets.googleapis.com cloudbilling.googleapis.com \
  bigquery.googleapis.com bigqueryconnection.googleapis.com bigquerystorage.googleapis.com \
  spanner.googleapis.com alloydb.googleapis.com servicenetworking.googleapis.com \
  compute.googleapis.com run.googleapis.com
gcloud services enable \
  artifactregistry.googleapis.com cloudbuild.googleapis.com secretmanager.googleapis.com \
  pubsub.googleapis.com dataflow.googleapis.com aiplatform.googleapis.com \
  storage.googleapis.com cloudtrace.googleapis.com telemetry.googleapis.com \
  logging.googleapis.com monitoring.googleapis.com

log "budget"
budget_count="$(gcloud billing budgets list --billing-account="${BILLING_ACCOUNT}" --format=json \
  | grep -c "projects/${PROJECT_NUMBER}\"" || true)"
if [ "${budget_count}" -eq 0 ]; then
  gcloud billing budgets create \
    --billing-account="${BILLING_ACCOUNT}" \
    --display-name="parlevel ${BUDGET_USD} USD" \
    --budget-amount="${BUDGET_USD}USD" \
    --filter-projects="projects/${PROJECT_ID}" \
    --threshold-rule=percent=0.25 \
    --threshold-rule=percent=0.5 \
    --threshold-rule=percent=1.0
fi
gcloud billing budgets list --billing-account="${BILLING_ACCOUNT}" \
  --format='table(displayName,amount.specifiedAmount.units,thresholdRules)'

log "service accounts"
create_sa() {
  local name="$1" title="$2" attempt
  # New projects allow only a few service account creations per minute.
  for attempt in 1 2 3 4 5 6; do
    if gcloud iam service-accounts describe "${name}@${PROJECT_ID}.iam.gserviceaccount.com" >/dev/null 2>&1; then
      return 0
    fi
    if gcloud iam service-accounts create "${name}" --display-name="${title}"; then
      return 0
    fi
    echo "  waiting 30 seconds for the service account quota (attempt ${attempt})"
    sleep 30
  done
  return 1
}
create_sa parlevel-deployer "GitHub Actions deployer"
create_sa parlevel-toolbox-read "Toolbox read service (Spanner reads)"
create_sa parlevel-bq-reader "BigQuery reads, impersonated by Toolbox"
create_sa parlevel-toolbox-write "Toolbox write service (draft orders only)"
create_sa parlevel-agent "Agent Runtime"
create_sa parlevel-pipeline "Pipelines and training jobs"
create_sa parlevel-dataflow "Dataflow workers"

sa() { echo "$1@${PROJECT_ID}.iam.gserviceaccount.com"; }
grant() {
  gcloud projects add-iam-policy-binding "${PROJECT_ID}" --member="serviceAccount:$(sa "$1")" \
    --role="$2" --condition=None --quiet >/dev/null
  echo "  $1 -> $2"
}

# The deployer creates and removes resources. It is the only identity GitHub can use.
for role in roles/run.admin roles/bigquery.admin roles/spanner.admin roles/aiplatform.user \
  roles/artifactregistry.admin roles/secretmanager.admin roles/pubsub.admin roles/dataflow.admin \
  roles/storage.admin roles/alloydb.admin roles/cloudbuild.builds.editor roles/logging.viewer \
  roles/monitoring.viewer roles/cloudtrace.user roles/serviceusage.serviceUsageConsumer \
  roles/compute.networkAdmin roles/servicenetworking.networksAdmin roles/iam.serviceAccountUser \
  roles/iam.serviceAccountViewer; do
  grant parlevel-deployer "${role}"
done
# Runtime identities get project level roles here only where no narrower scope exists.
# Dataset and database level grants are made by infra/up.sh once those resources exist.
grant parlevel-bq-reader roles/bigquery.jobUser
grant parlevel-bq-reader roles/bigquery.connectionUser
grant parlevel-agent roles/aiplatform.user
grant parlevel-agent roles/cloudtrace.agent
grant parlevel-agent roles/logging.logWriter
grant parlevel-toolbox-read roles/cloudtrace.agent
grant parlevel-toolbox-read roles/monitoring.metricWriter
grant parlevel-toolbox-write roles/cloudtrace.agent
grant parlevel-toolbox-write roles/monitoring.metricWriter
grant parlevel-pipeline roles/aiplatform.user
grant parlevel-pipeline roles/bigquery.jobUser
grant parlevel-dataflow roles/dataflow.worker
grant parlevel-dataflow roles/bigquery.jobUser
grant parlevel-dataflow roles/aiplatform.user

# Read only on the billing account, so the check and cost workflows can see the budget.
gcloud billing accounts add-iam-policy-binding "${BILLING_ACCOUNT}" \
  --member="serviceAccount:$(sa parlevel-deployer)" --role=roles/billing.viewer --quiet >/dev/null

gcloud iam service-accounts add-iam-policy-binding "$(sa parlevel-bq-reader)" \
  --member="serviceAccount:$(sa parlevel-toolbox-read)" \
  --role=roles/iam.serviceAccountTokenCreator --quiet >/dev/null

log "workload identity federation for ${REPO}"
if ! gcloud iam workload-identity-pools describe "${POOL}" --location=global >/dev/null 2>&1; then
  gcloud iam workload-identity-pools create "${POOL}" --location=global \
    --display-name="GitHub Actions"
fi
if ! gcloud iam workload-identity-pools providers describe "${PROVIDER}" \
  --workload-identity-pool="${POOL}" --location=global >/dev/null 2>&1; then
  gcloud iam workload-identity-pools providers create-oidc "${PROVIDER}" \
    --workload-identity-pool="${POOL}" --location=global \
    --issuer-uri="https://token.actions.githubusercontent.com" \
    --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref" \
    --attribute-condition="assertion.repository == '${REPO}'"
fi
gcloud iam service-accounts add-iam-policy-binding "$(sa parlevel-deployer)" \
  --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL}/attribute.repository/${REPO}" \
  --quiet >/dev/null

log "state bucket and registry"
BUCKET="gs://${PROJECT_ID}-parlevel"
if ! gcloud storage buckets describe "${BUCKET}" >/dev/null 2>&1; then
  gcloud storage buckets create "${BUCKET}" --location="${REGION}" \
    --uniform-bucket-level-access --public-access-prevention
  gcloud storage buckets update "${BUCKET}" --update-labels="${LABELS}"
fi
if ! gcloud artifacts repositories describe parlevel --location="${REGION}" >/dev/null 2>&1; then
  gcloud artifacts repositories create parlevel --location="${REGION}" \
    --repository-format=docker --labels="${LABELS}"
fi

log "bigquery connection for remote embedding models"
if ! bq show --connection "${PROJECT_ID}.us.parlevel-vertex" >/dev/null 2>&1; then
  bq mk --connection --location=US --project_id="${PROJECT_ID}" --connection_type=CLOUD_RESOURCE parlevel-vertex
fi
CONNECTION_SA="$(bq show --format=json --connection "${PROJECT_ID}.us.parlevel-vertex" \
  | python3 -c 'import sys, json; print(json.load(sys.stdin)["cloudResource"]["serviceAccountId"])')"
gcloud projects add-iam-policy-binding "${PROJECT_ID}" --member="serviceAccount:${CONNECTION_SA}" \
  --role=roles/aiplatform.user --condition=None --quiet >/dev/null
echo "  ${CONNECTION_SA} -> roles/aiplatform.user"

WIF_PROVIDER="projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL}/providers/${PROVIDER}"
cat > infra/project.env <<EOF
# Written by scripts/bootstrap.sh. Not secrets: the provider accepts only ${REPO}.
GCP_PROJECT_ID=${PROJECT_ID}
GCP_PROJECT_NUMBER=${PROJECT_NUMBER}
GCP_WIF_PROVIDER=${WIF_PROVIDER}
GCP_DEPLOYER_SA=$(sa parlevel-deployer)
EOF

log "done. Commit infra/project.env, or paste these four values into the repository variables."
grep -E '^GCP_(PROJECT_ID|PROJECT_NUMBER|WIF_PROVIDER|DEPLOYER_SA)=' infra/project.env
