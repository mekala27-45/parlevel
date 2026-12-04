#!/usr/bin/env bash
# Shared settings for infra/up.sh, infra/down.sh and the workflows.
set -euo pipefail

INFRA_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${INFRA_DIR}/.." && pwd)"
# shellcheck source=/dev/null
source "${INFRA_DIR}/versions.env"
if [ -f "${INFRA_DIR}/project.env" ]; then
  # shellcheck source=/dev/null
  source "${INFRA_DIR}/project.env"
fi

PROJECT_ID="${GCP_PROJECT_ID:?run scripts/bootstrap.sh first, or set GCP_PROJECT_ID}"
REGION="${PARLEVEL_REGION:-us-central1}"
LABELS="app=parlevel"
BQ_DATASET="${PARLEVEL_BQ_DATASET:-parlevel}"
BQ_TEST_DATASET="${BQ_DATASET}_test"
SPANNER_INSTANCE="${PARLEVEL_SPANNER_INSTANCE:-parlevel-trial}"
SPANNER_DATABASE="${PARLEVEL_SPANNER_DATABASE:-parlevel}"
ALLOYDB_CLUSTER="${PARLEVEL_ALLOYDB_CLUSTER:-parlevel-trial}"
ALLOYDB_INSTANCE="${PARLEVEL_ALLOYDB_INSTANCE:-parlevel-primary}"
BUCKET="gs://${PROJECT_ID}-parlevel"
TOPIC_ORDERS="parlevel-orders"

sa() { echo "$1@${PROJECT_ID}.iam.gserviceaccount.com"; }
log() { printf '\n== %s\n' "$*"; }

export CLOUDSDK_CORE_PROJECT="${PROJECT_ID}"
export PARLEVEL_PROJECT="${PROJECT_ID}"
