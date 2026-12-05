#!/usr/bin/env bash
# Bring up one tier of Parlevel. Idempotent: running it twice changes nothing.
#
#   infra/up.sh core     datasets, bucket paths, Spanner free trial, both Toolbox services
#   infra/up.sh ml       the online endpoint (python -m parlevel.model.endpoint deploy)
#   infra/up.sh stream   the Pub/Sub topic and subscription for the Dataflow demo
#   infra/up.sh memory   the AlloyDB free trial cluster and instance
#
# Agent Runtime is deployed by scripts/deploy_runtime.py after core, because it needs the
# Toolbox URLs.
source "$(dirname "$0")/lib.sh"
tier="${1:?usage: up.sh core|ml|stream|memory}"

up_core() {
  log "bigquery datasets"
  for ds in "${BQ_DATASET}" "${BQ_TEST_DATASET}"; do
    if ! bq --project_id="${PROJECT_ID}" show --dataset "${PROJECT_ID}:${ds}" >/dev/null 2>&1; then
      bq --project_id="${PROJECT_ID}" --location=US mk --dataset --label=app:parlevel \
        --description="Parlevel personal project" "${PROJECT_ID}:${ds}"
    fi
  done
  python -m parlevel.infra.grants bigquery

  log "spanner free trial instance"
  if ! gcloud spanner instances describe "${SPANNER_INSTANCE}" >/dev/null 2>&1; then
    gcloud spanner instances create "${SPANNER_INSTANCE}" \
      --instance-type=free-instance --config=regional-us-central1 \
      --description="parlevel trial" --expire-behavior=remove-after-grace-period \
      --labels="${LABELS}"
  fi
  if ! gcloud spanner databases describe "${SPANNER_DATABASE}" --instance="${SPANNER_INSTANCE}" >/dev/null 2>&1; then
    gcloud spanner databases create "${SPANNER_DATABASE}" --instance="${SPANNER_INSTANCE}" \
      --ddl-file="${ROOT_DIR}/parlevel/data/spanner_schema.sql"
  fi
  for pair in "parlevel-toolbox-read:roles/spanner.databaseReader" \
    "parlevel-toolbox-write:roles/spanner.databaseUser" \
    "parlevel-agent:roles/spanner.databaseUser" \
    "parlevel-dataflow:roles/spanner.databaseUser"; do
    gcloud spanner databases add-iam-policy-binding "${SPANNER_DATABASE}" \
      --instance="${SPANNER_INSTANCE}" --member="serviceAccount:$(sa "${pair%%:*}")" \
      --role="${pair##*:}" --quiet >/dev/null
  done

  log "toolbox services"
  deploy_toolbox toolbox-read parlevel-toolbox-read "${ROOT_DIR}/parlevel/tools/tools.yaml"
  deploy_toolbox toolbox-write parlevel-toolbox-write "${ROOT_DIR}/parlevel/tools/tools-write.yaml"
}

deploy_toolbox() {
  local service="$1" identity="$2" tools_file="$3" secret="$1-tools"
  if ! gcloud secrets describe "${secret}" >/dev/null 2>&1; then
    gcloud secrets create "${secret}" --replication-policy=automatic --labels="${LABELS}"
  fi
  # A new version only when the file changed.
  local latest
  latest="$(gcloud secrets versions access latest --secret="${secret}" 2>/dev/null || true)"
  if [ "${latest}" != "$(cat "${tools_file}")" ]; then
    gcloud secrets versions add "${secret}" --data-file="${tools_file}"
  fi
  gcloud secrets add-iam-policy-binding "${secret}" \
    --member="serviceAccount:$(sa "${identity}")" --role=roles/secretmanager.secretAccessor \
    --quiet >/dev/null
  gcloud run deploy "${service}" --image="${TOOLBOX_IMAGE}" --region="${REGION}" \
    --service-account="$(sa "${identity}")" --no-allow-unauthenticated \
    --set-secrets="/app/tools.yaml=${secret}:latest" \
    --args="--config=/app/tools.yaml,--address=0.0.0.0,--port=8080,--telemetry-gcp" \
    --set-env-vars="PROJECT_ID=${PROJECT_ID},BQ_DATASET=${BQ_DATASET},SPANNER_INSTANCE=${SPANNER_INSTANCE},SPANNER_DATABASE=${SPANNER_DATABASE},BQ_READER_SA=$(sa parlevel-bq-reader),GOOGLE_CLOUD_PROJECT=${PROJECT_ID}" \
    --min-instances=0 --max-instances=1 --cpu=1 --memory=512Mi --labels="${LABELS}" --quiet
  for caller in parlevel-agent parlevel-deployer; do
    gcloud run services add-iam-policy-binding "${service}" --region="${REGION}" \
      --member="serviceAccount:$(sa "${caller}")" --role=roles/run.invoker --quiet >/dev/null
  done
  gcloud run services describe "${service}" --region="${REGION}" --format='value(status.url)'
}

up_ml() {
  python -m parlevel.model.endpoint deploy
}

up_stream() {
  if ! gcloud pubsub topics describe "${TOPIC_ORDERS}" >/dev/null 2>&1; then
    gcloud pubsub topics create "${TOPIC_ORDERS}" --labels="${LABELS}" --message-retention-duration=1h
  fi
  if ! gcloud pubsub subscriptions describe "${TOPIC_ORDERS}-dataflow" >/dev/null 2>&1; then
    gcloud pubsub subscriptions create "${TOPIC_ORDERS}-dataflow" --topic="${TOPIC_ORDERS}" \
      --labels="${LABELS}" --ack-deadline=60 --expiration-period=2d
  fi
  gcloud pubsub topics add-iam-policy-binding "${TOPIC_ORDERS}" \
    --member="serviceAccount:$(sa parlevel-dataflow)" --role=roles/pubsub.viewer --quiet >/dev/null
  gcloud pubsub subscriptions add-iam-policy-binding "${TOPIC_ORDERS}-dataflow" \
    --member="serviceAccount:$(sa parlevel-dataflow)" --role=roles/pubsub.subscriber --quiet >/dev/null
}

up_memory() {
  log "alloydb free trial cluster"
  if ! gcloud compute addresses describe parlevel-alloydb-range --global >/dev/null 2>&1; then
    gcloud compute addresses create parlevel-alloydb-range --global --purpose=VPC_PEERING \
      --prefix-length=20 --network=default
  fi
  gcloud services vpc-peerings connect --service=servicenetworking.googleapis.com \
    --ranges=parlevel-alloydb-range --network=default 2>/dev/null || true
  if ! gcloud alloydb clusters describe "${ALLOYDB_CLUSTER}" --region="${REGION}" >/dev/null 2>&1; then
    # The postgres password is random and never stored: every sign in uses IAM.
    gcloud alloydb clusters create "${ALLOYDB_CLUSTER}" --region="${REGION}" \
      --subscription-type=TRIAL --network=default --database-version=POSTGRES_16 \
      --password="$(python -c 'import secrets; print(secrets.token_urlsafe(24))')"
    gcloud alloydb clusters update "${ALLOYDB_CLUSTER}" --region="${REGION}" \
      --update-labels="${LABELS}" --quiet || true
  fi
  if ! gcloud alloydb instances describe "${ALLOYDB_INSTANCE}" --cluster="${ALLOYDB_CLUSTER}" --region="${REGION}" >/dev/null 2>&1; then
    gcloud alloydb instances create "${ALLOYDB_INSTANCE}" --cluster="${ALLOYDB_CLUSTER}" \
      --region="${REGION}" --instance-type=PRIMARY --cpu-count=8 \
      --database-flags=alloydb.iam_authentication=on \
      --assign-inbound-public-ip=ASSIGN_IPV4
  fi
  # The deployer signs in from the workflows through the AlloyDB connector, with IAM. It needs
  # the superuser role once, to create the vector and alloydb_scann extensions.
  local user
  user="$(sa parlevel-deployer | sed 's/\.gserviceaccount\.com$//')"
  if ! gcloud alloydb users describe "${user}" --cluster="${ALLOYDB_CLUSTER}" --region="${REGION}" >/dev/null 2>&1; then
    gcloud alloydb users create "${user}" --cluster="${ALLOYDB_CLUSTER}" --region="${REGION}" \
      --type=IAM_BASED --db-roles=alloydbsuperuser
  fi
}

case "${tier}" in
  core) up_core ;;
  ml) up_ml ;;
  stream) up_stream ;;
  memory) up_memory ;;
  *) echo "unknown tier ${tier}" >&2; exit 2 ;;
esac
