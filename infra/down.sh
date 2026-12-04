#!/usr/bin/env bash
# Remove everything that bills while idle.
#
#   infra/down.sh          endpoint deployments, running Dataflow jobs, then the sentinel list
#   infra/down.sh nuke     everything Parlevel created, trials included
#
# The Spanner free trial instance and the AlloyDB free trial cluster cost nothing while their
# trials last, and a deleted trial may not be offered again, so the default leaves them.
# Cloud Run services and Agent Runtime run with zero minimum instances and cost nothing idle.
source "$(dirname "$0")/lib.sh"
mode="${1:-idle}"

down_endpoints() {
  log "online endpoints"
  local endpoint deployed
  for endpoint in $(gcloud ai endpoints list --region="${REGION}" --filter="labels.app=parlevel" --format='value(name)' 2>/dev/null); do
    for deployed in $(gcloud ai endpoints describe "${endpoint}" --region="${REGION}" --format='value(deployedModels[].id)' | tr ';' ' '); do
      gcloud ai endpoints undeploy-model "${endpoint}" --region="${REGION}" --deployed-model-id="${deployed}" --quiet
    done
  done
}

down_dataflow() {
  log "dataflow jobs"
  local job
  for job in $(gcloud dataflow jobs list --region="${REGION}" --status=active --format='value(JOB_ID)' 2>/dev/null); do
    gcloud dataflow jobs drain "${job}" --region="${REGION}" || gcloud dataflow jobs cancel "${job}" --region="${REGION}"
  done
}

nuke() {
  down_endpoints
  down_dataflow
  log "nuke: every resource with app=parlevel"
  for endpoint in $(gcloud ai endpoints list --region="${REGION}" --filter="labels.app=parlevel" --format='value(name)' 2>/dev/null); do
    gcloud ai endpoints delete "${endpoint}" --region="${REGION}" --quiet
  done
  python -m parlevel.infra.runtime delete-all || true
  for service in toolbox-read toolbox-write; do
    gcloud run services delete "${service}" --region="${REGION}" --quiet 2>/dev/null || true
  done
  gcloud alloydb clusters delete "${ALLOYDB_CLUSTER}" --region="${REGION}" --force --quiet 2>/dev/null || true
  gcloud spanner instances delete "${SPANNER_INSTANCE}" --quiet 2>/dev/null || true
  gcloud pubsub subscriptions delete "${TOPIC_ORDERS}-dataflow" --quiet 2>/dev/null || true
  gcloud pubsub topics delete "${TOPIC_ORDERS}" --quiet 2>/dev/null || true
  for ds in "${BQ_DATASET}" "${BQ_TEST_DATASET}"; do
    bq rm -r -f --dataset "${PROJECT_ID}:${ds}" 2>/dev/null || true
  done
}

case "${mode}" in
  idle)
    down_endpoints
    down_dataflow
    ;;
  nuke) nuke ;;
  *) echo "unknown mode ${mode}" >&2; exit 2 ;;
esac

log "still up and billing while idle"
python -m parlevel.infra.billable --table
